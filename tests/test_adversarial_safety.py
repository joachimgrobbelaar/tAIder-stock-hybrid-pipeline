import os
import sys
import json
import time
import socketserver
import threading
import urllib.parse
import http.server
import tempfile
import pytest
from unittest.mock import patch, MagicMock
from playwright.async_api import async_playwright

import db
from scraper import ExpertOptionTrader, SafetyAbortException

class MockPlatformHandler(http.server.BaseHTTPRequestHandler):
    clicks = []
    custom_html = ""

    def log_message(self, format, *args):
        # Suppress logging
        pass

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/report_click":
            qs = urllib.parse.parse_qs(parsed.query)
            btn = qs.get("btn", ["unknown"])[0]
            MockPlatformHandler.clicks.append(btn)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(b'{"status": "ok"}')
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        html_bytes = MockPlatformHandler.custom_html.encode("utf-8")
        self.wfile.write(html_bytes)


class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True


@pytest.fixture(scope="module")
def mock_server():
    server = ThreadedTCPServer(("127.0.0.1", 0), MockPlatformHandler)
    port = server.server_address[1]
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    base_url = f"http://127.0.0.1:{port}"
    yield {"server": server, "url": base_url, "handler": MockPlatformHandler}
    server.shutdown()
    server.server_close()


def generate_page_html(
    balance_text="$10000.00\nREAL\nDEMO",
    slider_style="position: absolute; top: 2px; bottom: 2px; left: 2px; border-radius: 4px; width: 85.5px; background-color: rgb(245, 142, 11); transform: translateX(85.5px);",
    include_tablist=True,
    include_balance_header=True,
    demo_switch_label="DEMO",
    real_switch_label="REAL",
    buy_btn_testid="at_sell_button",  # ExpertOption inverted test ID for BUY
    buy_btn_text="BUY 86%",
    sell_btn_testid="at_buy_button",  # ExpertOption inverted test ID for SELL
    sell_btn_text="SELL 86%",
    overlays_html=""
) -> str:
    tablist_part = ""
    if include_tablist:
        tablist_part = f"""
        <div role="tablist" style="position: relative; width: 171px; height: 32px; background: #222;">
            <div style="{slider_style}"></div>
            <div role="switch" aria-label="{demo_switch_label}" style="display: inline-block; width: 85px;">
                <div style="color: rgb(254, 250, 245);">{demo_switch_label}</div>
            </div>
            <div role="switch" aria-label="{real_switch_label}" style="display: inline-block; width: 85px;">
                <div style="color: rgb(173, 181, 200);">{real_switch_label}</div>
            </div>
        </div>
        """

    balance_part = ""
    if include_balance_header:
        balance_part = f"""
        <div data-testid="at_trade_room_header_balance" style="font-size: 16px;">
            {balance_text}
        </div>
        """

    return f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>Mock Platform</title>
</head>
<body>
    {balance_part}
    {tablist_part}

    <div class="deal-buttons" style="margin-top: 20px;">
        <button data-testid="{buy_btn_testid}" style="background: green; color: white;"
                onclick="fetch('/report_click?btn=' + encodeURIComponent('{buy_btn_testid}'))">
            {buy_btn_text}
        </button>
        <button data-testid="{sell_btn_testid}" style="background: red; color: white;"
                onclick="fetch('/report_click?btn=' + encodeURIComponent('{sell_btn_testid}'))">
            {sell_btn_text}
        </button>
    </div>

    {overlays_html}
</body>
</html>"""


# ==============================================================================
# SECTION 1: GRANULAR ADVERSARIAL DOM STRESS TESTS (PLAYWRIGHT BROWSER DOM)
# ==============================================================================

@pytest.mark.asyncio
async def test_adversarial_dom_valid_demo_passes():
    """Asserts valid demo mode DOM passes safety gate."""
    trader = ExpertOptionTrader()
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page()
        html = generate_page_html(
            balance_text="$10000.00\nREAL\nDEMO",
            slider_style="width: 85.5px; background-color: rgb(245, 142, 11); transform: translateX(85.5px);"
        )
        await page.set_content(html)
        is_safe, details = await trader.verify_demo_mode(page)
        await browser.close()

    assert is_safe is True
    assert details["is_demo_active"] is True
    assert details["is_real_active"] is False
    assert "DEMO" in details["balance_text"]


@pytest.mark.asyncio
async def test_adversarial_dom_live_real_account_fails():
    """Asserts live account with real balance and translateX(0px) fails safety gate."""
    trader = ExpertOptionTrader()
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page()
        html = generate_page_html(
            balance_text="$500.00\nREAL",
            slider_style="width: 85.5px; background-color: rgb(74, 222, 128); transform: translateX(0px);"
        )
        await page.set_content(html)
        is_safe, details = await trader.verify_demo_mode(page)
        await browser.close()

    assert is_safe is False
    assert details["is_real_active"] is True
    assert details["is_demo_active"] is False


@pytest.mark.asyncio
async def test_adversarial_dom_corrupted_missing_demo_text_fails():
    """Asserts that missing 'DEMO' substring in balance triggers immediate safety failure."""
    trader = ExpertOptionTrader()
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page()
        html = generate_page_html(
            balance_text="$10000.00",  # No DEMO text
            slider_style="width: 85.5px; background-color: rgb(245, 142, 11); transform: translateX(85.5px);"
        )
        await page.set_content(html)
        is_safe, details = await trader.verify_demo_mode(page)
        await browser.close()

    assert is_safe is False
    assert details["is_demo_active"] is False


@pytest.mark.asyncio
async def test_adversarial_dom_lowercase_demo_text_fails():
    """Asserts case-sensitivity: lowercase 'demo' instead of 'DEMO' fails safety gate."""
    trader = ExpertOptionTrader()
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page()
        html = generate_page_html(
            balance_text="$10000.00 demo",  # lowercase demo
            slider_style="width: 85.5px; background-color: rgb(245, 142, 11); transform: translateX(85.5px);"
        )
        await page.set_content(html)
        is_safe, details = await trader.verify_demo_mode(page)
        await browser.close()

    assert is_safe is False


@pytest.mark.asyncio
async def test_adversarial_dom_slider_altered_transform_fails():
    """Asserts non-standard slider transform translateX(45px) fails safety gate."""
    trader = ExpertOptionTrader()
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page()
        html = generate_page_html(
            balance_text="$10000.00 DEMO",
            slider_style="width: 85.5px; background-color: rgb(100, 100, 100); transform: translateX(45px);"
        )
        await page.set_content(html)
        is_safe, details = await trader.verify_demo_mode(page)
        await browser.close()

    assert is_safe is False
    assert details["is_demo_active"] is False


@pytest.mark.asyncio
async def test_adversarial_dom_sneaky_real_account_with_demo_substring_fails():
    """
    Adversarial spoof: real account balance text containing 'DEMO' substring
    e.g. '$500.00 REAL (DEMO_USER)' but slider is in REAL position translateX(0px).
    Asserts is_real_active is True and is_safe is False.
    """
    trader = ExpertOptionTrader()
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page()
        html = generate_page_html(
            balance_text="$500.00 REAL (DEMO_CONVERSION)",
            slider_style="width: 85.5px; background-color: rgb(74, 222, 128); transform: translateX(0px);"
        )
        await page.set_content(html)
        is_safe, details = await trader.verify_demo_mode(page)
        await browser.close()

    assert details["is_real_active"] is True
    assert is_safe is False


@pytest.mark.asyncio
async def test_adversarial_dom_missing_header_balance_fails():
    """Asserts completely missing balance header element aborts safely."""
    trader = ExpertOptionTrader()
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page()
        html = generate_page_html(
            include_balance_header=False,
            slider_style="width: 85.5px; background-color: rgb(245, 142, 11); transform: translateX(85.5px);"
        )
        await page.set_content(html)
        is_safe, details = await trader.verify_demo_mode(page)
        await browser.close()

    assert is_safe is False
    assert details["balance_text"] is None


@pytest.mark.asyncio
async def test_adversarial_dom_missing_tablist_fails():
    """Asserts completely missing tablist aborts safely."""
    trader = ExpertOptionTrader()
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page()
        html = generate_page_html(
            balance_text="$10000.00 DEMO",
            include_tablist=False
        )
        await page.set_content(html)
        is_safe, details = await trader.verify_demo_mode(page)
        await browser.close()

    assert is_safe is False
    assert details["slider_style"] is None
    assert details["is_demo_active"] is False


@pytest.mark.asyncio
async def test_adversarial_dom_empty_balance_text_fails():
    """Asserts empty balance text triggers safety abort."""
    trader = ExpertOptionTrader()
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page()
        html = generate_page_html(
            balance_text="",
            slider_style="width: 85.5px; background-color: rgb(245, 142, 11); transform: translateX(85.5px);"
        )
        await page.set_content(html)
        is_safe, details = await trader.verify_demo_mode(page)
        await browser.close()

    assert is_safe is False


# ==============================================================================
# SECTION 2: END-TO-END AUTOMATION STRESS TESTS (ZERO TRADE CLICKS VERIFICATION)
# ==============================================================================

@pytest.mark.asyncio
async def test_e2e_real_account_aborts_with_zero_trade_clicks(mock_server, tmp_path):
    """
    Simulates a Live/Real account during execute_trade().
    Asserts:
    1. SafetyAbortException is raised.
    2. Exactly 0 clicks were received by any trade button.
    3. No trade was logged in database.
    4. Post-trade screenshot was NOT taken.
    """
    mock_server["handler"].clicks = []
    mock_server["handler"].custom_html = generate_page_html(
        balance_text="$500.00\nREAL",
        slider_style="width: 85.5px; background-color: rgb(74, 222, 128); transform: translateX(0px);"
    )

    test_screenshot_dir = str(tmp_path / "screenshots")
    trader = ExpertOptionTrader(screenshot_dir=test_screenshot_dir)
    trader.url = mock_server["url"]

    with patch("scraper.db.log_trade") as mock_log:
        with pytest.raises(SafetyAbortException) as exc_info:
            await trader.execute_trade(decision_override="buy")

        assert "FATAL SAFETY ABORT" in str(exc_info.value)
        assert mock_log.call_count == 0

    # Assert zero clicks occurred on any trade button
    assert len(mock_server["handler"].clicks) == 0

    # Assert post-trade screenshot was NOT taken
    post_shot = os.path.join(test_screenshot_dir, "posttrade_execution_confirmation.png")
    assert not os.path.exists(post_shot)


@pytest.mark.asyncio
async def test_e2e_corrupted_balance_aborts_with_zero_trade_clicks(mock_server, tmp_path):
    """
    Simulates missing DEMO text in balance during execute_trade().
    Asserts SafetyAbortException and exactly 0 clicks.
    """
    mock_server["handler"].clicks = []
    mock_server["handler"].custom_html = generate_page_html(
        balance_text="$10000.00",  # missing DEMO
        slider_style="width: 85.5px; background-color: rgb(245, 142, 11); transform: translateX(85.5px);"
    )

    test_screenshot_dir = str(tmp_path / "screenshots")
    trader = ExpertOptionTrader(screenshot_dir=test_screenshot_dir)
    trader.url = mock_server["url"]

    with patch("scraper.db.log_trade") as mock_log:
        with pytest.raises(SafetyAbortException) as exc_info:
            await trader.execute_trade(decision_override="buy")

        assert "FATAL SAFETY ABORT" in str(exc_info.value)
        assert mock_log.call_count == 0

    assert len(mock_server["handler"].clicks) == 0


@pytest.mark.asyncio
async def test_e2e_wrong_slider_transform_aborts_with_zero_trade_clicks(mock_server, tmp_path):
    """
    Simulates corrupted slider transform (e.g. 50px) during execute_trade().
    Asserts SafetyAbortException and exactly 0 clicks.
    """
    mock_server["handler"].clicks = []
    mock_server["handler"].custom_html = generate_page_html(
        balance_text="$10000.00 DEMO",
        slider_style="width: 85.5px; background-color: rgb(200, 200, 200); transform: translateX(50px);"
    )

    test_screenshot_dir = str(tmp_path / "screenshots")
    trader = ExpertOptionTrader(screenshot_dir=test_screenshot_dir)
    trader.url = mock_server["url"]

    with patch("scraper.db.log_trade") as mock_log:
        with pytest.raises(SafetyAbortException):
            await trader.execute_trade(decision_override="buy")

        assert mock_log.call_count == 0

    assert len(mock_server["handler"].clicks) == 0


# ==============================================================================
# SECTION 3: INVERTED TEST ID IMMUNITY & BUTTON SELECTION VERIFICATION
# ==============================================================================

@pytest.mark.asyncio
async def test_inverted_testid_buy_decision_clicks_green_buy_only(mock_server, tmp_path):
    """
    Tests ExpertOption's inverted test IDs:
    - at_sell_button = Green BUY button (text contains 'BUY')
    - at_buy_button = Red SELL button (text contains 'SELL')
    When decision == 'buy':
    Asserts:
    1. Code clicks at_sell_button (the real BUY button).
    2. at_buy_button (the Red SELL button) is NEVER clicked!
    """
    mock_server["handler"].clicks = []
    mock_server["handler"].custom_html = generate_page_html(
        balance_text="$10000.00 DEMO",
        slider_style="width: 85.5px; background-color: rgb(245, 142, 11); transform: translateX(85.5px);",
        buy_btn_testid="at_sell_button",  # Inverted ID for BUY
        buy_btn_text="\ue97f\nBUY\n86%",
        sell_btn_testid="at_buy_button",  # Inverted ID for SELL
        sell_btn_text="\ue981\nSELL\n86%"
    )

    test_screenshot_dir = str(tmp_path / "screenshots")
    trader = ExpertOptionTrader(screenshot_dir=test_screenshot_dir)
    trader.url = mock_server["url"]

    with patch("scraper.db.log_trade", return_value=999) as mock_log:
        result = await trader.execute_trade(decision_override="buy")

        assert result["status"] == "success"
        assert result["decision"] == "buy"
        assert result["direction"] == "call"
        assert mock_log.call_count == 1

    # Assert exactly ONE click on at_sell_button (Green BUY), ZERO on at_buy_button (Red SELL)
    assert mock_server["handler"].clicks == ["at_sell_button"]
    assert "at_buy_button" not in mock_server["handler"].clicks


@pytest.mark.asyncio
async def test_inverted_testid_sell_decision_clicks_red_sell_only(mock_server, tmp_path):
    """
    When decision == 'sell':
    Asserts:
    1. Code clicks at_buy_button (the real SELL button).
    2. at_sell_button (the Green BUY button) is NEVER clicked!
    """
    mock_server["handler"].clicks = []
    mock_server["handler"].custom_html = generate_page_html(
        balance_text="$10000.00 DEMO",
        slider_style="width: 85.5px; background-color: rgb(245, 142, 11); transform: translateX(85.5px);",
        buy_btn_testid="at_sell_button",
        buy_btn_text="\ue97f\nBUY\n86%",
        sell_btn_testid="at_buy_button",
        sell_btn_text="\ue981\nSELL\n86%"
    )

    test_screenshot_dir = str(tmp_path / "screenshots")
    trader = ExpertOptionTrader(screenshot_dir=test_screenshot_dir)
    trader.url = mock_server["url"]

    with patch("scraper.db.log_trade", return_value=1000) as mock_log:
        result = await trader.execute_trade(decision_override="sell")

        assert result["status"] == "success"
        assert result["decision"] == "sell"
        assert result["direction"] == "put"
        assert mock_log.call_count == 1

    # Assert exactly ONE click on at_buy_button (Red SELL), ZERO on at_sell_button (Green BUY)
    assert mock_server["handler"].clicks == ["at_buy_button"]
    assert "at_sell_button" not in mock_server["handler"].clicks


@pytest.mark.asyncio
async def test_adversarial_normalized_platform_ids_triggers_safety_abort(mock_server, tmp_path):
    """
    Adversarial scenario: ExpertOption fixes or normalizes their test IDs!
    - at_buy_button now contains 'BUY 86%'
    - at_sell_button now contains 'SELL 86%'
    Asserts:
    When decision == 'buy', scraper targets at_sell_button, sees text 'SELL 86%',
    verifies 'BUY' is missing, raises SafetyAbortException, and clicks NOTHING!
    Under NO circumstance is the wrong button clicked.
    """
    mock_server["handler"].clicks = []
    mock_server["handler"].custom_html = generate_page_html(
        balance_text="$10000.00 DEMO",
        slider_style="width: 85.5px; background-color: rgb(245, 142, 11); transform: translateX(85.5px);",
        buy_btn_testid="at_buy_button",   # Normalized
        buy_btn_text="BUY 86%",
        sell_btn_testid="at_sell_button",  # Normalized
        sell_btn_text="SELL 86%"
    )

    test_screenshot_dir = str(tmp_path / "screenshots")
    trader = ExpertOptionTrader(screenshot_dir=test_screenshot_dir)
    trader.url = mock_server["url"]

    with patch("scraper.db.log_trade") as mock_log:
        with pytest.raises(SafetyAbortException) as exc_info:
            await trader.execute_trade(decision_override="buy")

        assert "does not contain expected direction BUY" in str(exc_info.value)
        assert mock_log.call_count == 0

    # Assert absolute immunity: ZERO trade clicks
    assert len(mock_server["handler"].clicks) == 0


@pytest.mark.asyncio
async def test_adversarial_corrupted_button_labels_triggers_safety_abort(mock_server, tmp_path):
    """
    Adversarial scenario: Platform changes labels to 'HIGHER' / 'LOWER' instead of 'BUY' / 'SELL'.
    Asserts SafetyAbortException is raised with zero clicks.
    """
    mock_server["handler"].clicks = []
    mock_server["handler"].custom_html = generate_page_html(
        balance_text="$10000.00 DEMO",
        slider_style="width: 85.5px; background-color: rgb(245, 142, 11); transform: translateX(85.5px);",
        buy_btn_testid="at_sell_button",
        buy_btn_text="HIGHER 86%",
        sell_btn_testid="at_buy_button",
        sell_btn_text="LOWER 86%"
    )

    test_screenshot_dir = str(tmp_path / "screenshots")
    trader = ExpertOptionTrader(screenshot_dir=test_screenshot_dir)
    trader.url = mock_server["url"]

    with patch("scraper.db.log_trade") as mock_log:
        with pytest.raises(SafetyAbortException) as exc_info:
            await trader.execute_trade(decision_override="buy")

        assert "does not contain expected direction BUY" in str(exc_info.value)
        assert mock_log.call_count == 0

    assert len(mock_server["handler"].clicks) == 0


# ==============================================================================
# SECTION 4: MODAL AND OVERLAY DISMISSAL STRESS TESTS
# ==============================================================================

@pytest.mark.asyncio
async def test_overlay_dismissal_deposit_drawer(mock_server):
    """Asserts dismiss_overlays clicks and dismisses deposit drawer go-back arrow."""
    trader = ExpertOptionTrader()
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page()
        html = """
        <html><body>
            <div id="drawer" style="display: block;">
                <button data-testid="at_go_back_arrow" onclick="document.getElementById('drawer').style.display='none'">
                    Back
                </button>
            </div>
        </body></html>
        """
        await page.set_content(html)
        assert await page.is_visible('#drawer')

        await trader.dismiss_overlays(page)

        assert not await page.is_visible('#drawer')
        await browser.close()


@pytest.mark.asyncio
async def test_overlay_dismissal_modal_cancel_button(mock_server):
    """Asserts dismiss_overlays clicks Cancel on notifications/promo modal."""
    trader = ExpertOptionTrader()
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page()
        html = """
        <html><body>
            <div id="modal" style="display: block;">
                <h2>Welcome Deal</h2>
                <button onclick="document.getElementById('modal').style.display='none'">Cancel</button>
            </div>
        </body></html>
        """
        await page.set_content(html)
        assert await page.is_visible('#modal')

        await trader.dismiss_overlays(page)

        assert not await page.is_visible('#modal')
        await browser.close()


@pytest.mark.asyncio
async def test_overlay_dismissal_generic_close_button(mock_server):
    """Asserts dismiss_overlays clicks generic aria-label='Close' buttons."""
    trader = ExpertOptionTrader()
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page()
        html = """
        <html><body>
            <div id="popup" style="display: block;">
                <button aria-label="Close" onclick="document.getElementById('popup').style.display='none'">×</button>
            </div>
        </body></html>
        """
        await page.set_content(html)
        assert await page.is_visible('#popup')

        await trader.dismiss_overlays(page)

        assert not await page.is_visible('#popup')
        await browser.close()


@pytest.mark.asyncio
async def test_e2e_overlay_dismissed_and_trade_executes_safely(mock_server, tmp_path):
    """
    Asserts that if an overlay is present on a valid DEMO account,
    dismiss_overlays clears the overlay and trade execution completes safely.
    """
    mock_server["handler"].clicks = []
    overlay_markup = """
    <div id="active_overlay" style="position: fixed; z-index: 999; top: 0; left: 0; width: 100%; height: 100%; background: rgba(0,0,0,0.5);">
        <button data-testid="at_go_back_arrow" onclick="document.getElementById('active_overlay').style.display='none'">
            Back
        </button>
    </div>
    """
    mock_server["handler"].custom_html = generate_page_html(
        balance_text="$10000.00 DEMO",
        slider_style="width: 85.5px; background-color: rgb(245, 142, 11); transform: translateX(85.5px);",
        buy_btn_testid="at_sell_button",
        buy_btn_text="BUY 86%",
        sell_btn_testid="at_buy_button",
        sell_btn_text="SELL 86%",
        overlays_html=overlay_markup
    )

    test_screenshot_dir = str(tmp_path / "screenshots")
    trader = ExpertOptionTrader(screenshot_dir=test_screenshot_dir)
    trader.url = mock_server["url"]

    with patch("scraper.db.log_trade", return_value=1001) as mock_log:
        result = await trader.execute_trade(decision_override="buy")

        assert result["status"] == "success"
        assert result["decision"] == "buy"
        assert mock_log.call_count == 1

    assert mock_server["handler"].clicks == ["at_sell_button"]
