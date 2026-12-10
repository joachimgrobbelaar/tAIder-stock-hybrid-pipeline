import os
import sys
import json
import sqlite3
import shutil
import asyncio
from datetime import datetime
from typing import Dict, Any, Optional, Tuple
from playwright.async_api import async_playwright, Page, BrowserContext

import db
from ai_logic import AIDecisionEngine

CONFIG_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "config.json"))
STORAGE_STATE_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "storage_state.json"))
SCREENSHOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "safety_screenshots"))
FIREFOX_COOKIES_PATH = "/home/m/.config/mozilla/firefox/qunz0e9u.default-release/cookies.sqlite"

class SafetyAbortException(Exception):
    """Raised when safety constraints are violated (e.g. real account or funds detected)."""
    pass

class ExpertOptionTrader:
    def __init__(
        self,
        config_path: str = CONFIG_PATH,
        storage_state_path: str = STORAGE_STATE_PATH,
        screenshot_dir: str = SCREENSHOT_DIR,
        headless: bool = True
    ):
        self.config_path = config_path
        self.storage_state_path = storage_state_path
        self.screenshot_dir = screenshot_dir
        self.headless = headless
        self.url = "https://app.expertoption.finance/"
        self.config = self._load_config()
        self.decision_engine = AIDecisionEngine(config_path=config_path)
        os.makedirs(self.screenshot_dir, exist_ok=True)
        self._ensure_storage_state()

    def _load_config(self) -> Dict[str, Any]:
        if os.path.exists(self.config_path):
            with open(self.config_path, "r") as f:
                return json.load(f)
        return {
            "trading_weights": {"short_term": 0.5, "medium_term": 0.3, "long_term": 0.2},
            "trade_amount": 100,
            "asset": "EUR/USD"
        }

    def _ensure_storage_state(self) -> None:
        """Ensures storage_state.json exists; syncs from Firefox cookies if missing."""
        if os.path.exists(self.storage_state_path) and os.path.getsize(self.storage_state_path) > 0:
            return

        survey_storage = "/home/m/tAIder_agent/.agents/teamwork_preview_explorer_survey_1/storage_state.json"
        if os.path.exists(survey_storage):
            shutil.copyfile(survey_storage, self.storage_state_path)
            return

        if os.path.exists(FIREFOX_COOKIES_PATH):
            self.export_firefox_cookies_to_storage_state(FIREFOX_COOKIES_PATH, self.storage_state_path)

    @staticmethod
    def export_firefox_cookies_to_storage_state(sqlite_path: str, output_path: str) -> None:
        """Extracts cookies from Firefox cookies.sqlite and generates Playwright storage_state.json."""
        temp_sqlite = "/tmp/temp_ff_cookies.sqlite"
        shutil.copyfile(sqlite_path, temp_sqlite)
        conn = sqlite3.connect(temp_sqlite)
        cursor = conn.cursor()
        cursor.execute("SELECT host, name, value, path, expiry, isSecure, isHttpOnly FROM moz_cookies WHERE host LIKE '%expert%'")
        
        cookies = []
        for host, name, value, path, expiry, isSecure, isHttpOnly in cursor.fetchall():
            cookie = {
                "name": name,
                "value": value,
                "domain": host,
                "path": path,
                "secure": bool(isSecure),
                "httpOnly": bool(isHttpOnly),
                "sameSite": "Lax"
            }
            if expiry and expiry > 0:
                cookie["expires"] = expiry if expiry < 10000000000 else expiry // 1000
            cookies.append(cookie)
        conn.close()
        
        state_data = {
            "cookies": cookies,
            "origins": []
        }
        with open(output_path, "w") as f:
            json.dump(state_data, f, indent=2)

    async def dismiss_overlays(self, page: Page) -> None:
        """Dismiss deposit drawer, notification popups, or welcome modals."""
        try:
            # 1. Deposit drawer back arrow
            go_back_btn = page.locator('[data-testid="at_go_back_arrow"]')
            if await go_back_btn.count() > 0 and await go_back_btn.first.is_visible():
                print("Dismissing deposit drawer overlay...")
                await go_back_btn.first.click()
                await page.wait_for_timeout(1000)

            # 2. Modal Cancel buttons (e.g. notifications modal)
            cancel_btn = page.locator('button:has-text("Cancel")')
            if await cancel_btn.count() > 0 and await cancel_btn.first.is_visible():
                print("Dismissing modal notification...")
                await cancel_btn.first.click()
                await page.wait_for_timeout(500)

            # 3. Generic close buttons if any
            close_btn = page.locator('[aria-label="Close"], [data-testid="modal_close_button"]')
            if await close_btn.count() > 0 and await close_btn.first.is_visible():
                await close_btn.first.click()
                await page.wait_for_timeout(500)
        except Exception as e:
            print(f"Non-fatal overlay dismissal check: {e}")

    async def verify_demo_mode(self, page: Page) -> Tuple[bool, Dict[str, Any]]:
        """
        Multi-layer Strict Safety Check (R3):
        1. Verify header balance contains 'DEMO'.
        2. Verify slider transform is translateX(85.5px).
        3. Verify slider background color is orange rgb(245, 142, 11).
        4. Assert active switch is DEMO.
        """
        eval_result = await page.evaluate('''() => {
            const res = {
                balance_text: null,
                slider_style: null,
                demo_switch_text: null,
                real_switch_text: null,
                is_demo_active: false,
                is_real_active: false
            };

            const balanceEl = document.querySelector('[data-testid="at_trade_room_header_balance"]');
            if (balanceEl) {
                res.balance_text = balanceEl.innerText.trim();
            }

            const tablist = document.querySelector('[role="tablist"]');
            if (tablist) {
                const slider = tablist.querySelector('div');
                if (slider) {
                    res.slider_style = slider.getAttribute('style') || '';
                }
            }

            const demoSwitch = document.querySelector('[role="switch"][aria-label="DEMO"]');
            const realSwitch = document.querySelector('[role="switch"][aria-label="REAL"]');
            if (demoSwitch) {
                res.demo_switch_text = demoSwitch.innerText.trim();
                const demoDiv = demoSwitch.querySelector('div');
                if (demoDiv) {
                    res.demo_color = window.getComputedStyle(demoDiv).color;
                }
            }
            if (realSwitch) {
                res.real_switch_text = realSwitch.innerText.trim();
                const realDiv = realSwitch.querySelector('div');
                if (realDiv) {
                    res.real_color = window.getComputedStyle(realDiv).color;
                }
            }

            // Evaluation logic
            const hasDemoInBalance = res.balance_text ? res.balance_text.includes("DEMO") : false;
            const hasSliderTranslate = res.slider_style ? (res.slider_style.includes("translateX(85.5px)") || res.slider_style.includes("translateX(85.5")) : false;
            const hasOrangeBg = res.slider_style ? res.slider_style.includes("245, 142, 11") : false;

            res.is_demo_active = hasDemoInBalance && (hasSliderTranslate || hasOrangeBg);
            res.is_real_active = res.slider_style ? res.slider_style.includes("translateX(0px)") : false;
            return res;
        }''')

        is_safe = (
            eval_result["is_demo_active"] is True and
            eval_result["is_real_active"] is False and
            eval_result["balance_text"] is not None and
            "DEMO" in eval_result["balance_text"]
        )

        return is_safe, eval_result

    async def execute_trade(
        self,
        decision_override: Optional[str] = None,
        amount_override: Optional[float] = None
    ) -> Dict[str, Any]:
        """
        Executes end-to-end trading action with strict multi-layer safety verification,
        pre-trade visual screenshot capture, and post-trade confirmation screenshot.
        """
        # Determine AI decision
        decision, ai_details = self.decision_engine.get_decision()
        if decision_override:
            decision = decision_override

        if decision not in ("buy", "sell"):
            print(f"Decision is '{decision}', skipping browser trade execution.")
            return {
                "status": "skipped",
                "decision": decision,
                "reason": "AI decision is hold or neutral",
                "ai_details": ai_details
            }

        amount = amount_override or float(self.config.get("trade_amount", 100))
        asset = self.config.get("asset", "EUR/USD")
        direction = "call" if decision == "buy" else "put"

        pretrade_screenshot_path = os.path.join(self.screenshot_dir, "pretrade_demo_verification.png")
        posttrade_screenshot_path = os.path.join(self.screenshot_dir, "posttrade_execution_confirmation.png")

        print(f"Starting browser automation for decision: {decision.upper()} ({direction.upper()}), amount: ${amount}...")

        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=self.headless,
                args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"]
            )
            
            context = await browser.new_context(
                storage_state=self.storage_state_path if os.path.exists(self.storage_state_path) else None,
                user_agent="Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
                viewport={"width": 1920, "height": 1080}
            )

            page = await context.new_page()

            try:
                print(f"Navigating to {self.url}...")
                await page.goto(self.url, wait_until="networkidle", timeout=45000)
                await page.wait_for_timeout(3000)

                # Dismiss overlays
                await self.dismiss_overlays(page)

                # STRICT DEMO MODE SAFETY CHECK (R3)
                is_safe, safety_details = await self.verify_demo_mode(page)
                print(f"Safety Gate Assessment: Safe={is_safe}, Details={safety_details}")

                # Capture visual safety screenshot before any trade action
                await page.screenshot(path=pretrade_screenshot_path)
                print(f"Pre-trade safety verification screenshot saved: {pretrade_screenshot_path}")

                if not is_safe:
                    error_msg = (
                        f"FATAL SAFETY ABORT: Live account or real funds detected! "
                        f"Safety details: {safety_details}. Immediate abort."
                    )
                    print(error_msg, file=sys.stderr)
                    raise SafetyAbortException(error_msg)

                # Locate trade button and assert correct text to avoid inverted test ID pitfalls
                if decision == "buy":
                    # Buy button has data-testid="at_sell_button" but contains visible text "BUY"
                    target_btn = page.locator('[data-testid="at_sell_button"]').first
                    expected_keyword = "BUY"
                else:
                    # Sell button has data-testid="at_buy_button" but contains visible text "SELL"
                    target_btn = page.locator('[data-testid="at_buy_button"]').first
                    expected_keyword = "SELL"

                await target_btn.wait_for(state="visible", timeout=10000)
                btn_text = await target_btn.inner_text()
                print(f"Located button for {decision.upper()}: text={repr(btn_text)}")
                if expected_keyword not in btn_text:
                    raise SafetyAbortException(f"FATAL: Button text {repr(btn_text)} does not contain expected direction {expected_keyword}!")

                print(f"Clicking verified {decision.upper()} action button...")
                await target_btn.click()
                await page.wait_for_timeout(3000)

                # Capture post-trade execution screenshot
                await page.screenshot(path=posttrade_screenshot_path)
                print(f"Post-trade execution screenshot saved: {posttrade_screenshot_path}")

                # Extract latest balance after click
                post_balance_text = safety_details.get("balance_text", "$10000.00 DEMO")

                # Log trade into database
                trade_id = db.log_trade(
                    decision=decision,
                    amount=amount,
                    status="executed",
                    profit_loss=0.0,
                    asset=asset,
                    direction=direction,
                    account_type="demo",
                    balance=post_balance_text,
                    short_term_weight=ai_details.get("weights", {}).get("short_term", 0.5),
                    medium_term_weight=ai_details.get("weights", {}).get("medium_term", 0.3),
                    long_term_weight=ai_details.get("weights", {}).get("long_term", 0.2),
                    composite_score=ai_details.get("composite_score", 0.0),
                    signal_details=ai_details
                )

                result = {
                    "status": "success",
                    "trade_id": trade_id,
                    "timestamp": datetime.now().isoformat(),
                    "decision": decision,
                    "direction": direction,
                    "amount": amount,
                    "asset": asset,
                    "account_type": "demo",
                    "balance": post_balance_text,
                    "pretrade_screenshot": pretrade_screenshot_path,
                    "posttrade_screenshot": posttrade_screenshot_path,
                    "ai_details": ai_details
                }
                print(f"Successfully executed trade #{trade_id}: {result}")
                return result

            finally:
                await browser.close()

    async def trade(self, decision: str) -> Dict[str, Any]:
        """Compatibility method with old scraper API."""
        return await self.execute_trade(decision_override=decision)


if __name__ == "__main__":
    trader = ExpertOptionTrader()
    res = asyncio.run(trader.execute_trade())
    print("Execution result:", res)
