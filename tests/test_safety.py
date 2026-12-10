import os
import pytest
from unittest.mock import AsyncMock, patch
from scraper import ExpertOptionTrader, SafetyAbortException

def test_screenshot_directory_initialized(tmp_path):
    screenshot_dir = str(tmp_path / "test_screenshots")
    trader = ExpertOptionTrader(screenshot_dir=screenshot_dir)
    assert os.path.exists(screenshot_dir)

@pytest.mark.asyncio
async def test_verify_demo_mode_passes_on_valid_demo():
    trader = ExpertOptionTrader()
    mock_page = AsyncMock()
    mock_page.evaluate.return_value = {
        "balance_text": "$10000.00 DEMO",
        "slider_style": "width: 85.5px; background-color: rgb(245, 142, 11); transform: translateX(85.5px);",
        "demo_switch_text": "DEMO",
        "real_switch_text": "REAL",
        "is_demo_active": True,
        "is_real_active": False
    }

    is_safe, details = await trader.verify_demo_mode(mock_page)
    assert is_safe is True
    assert details["is_demo_active"] is True
    assert details["is_real_active"] is False

@pytest.mark.asyncio
async def test_verify_demo_mode_fails_on_real_account():
    trader = ExpertOptionTrader()
    mock_page = AsyncMock()
    mock_page.evaluate.return_value = {
        "balance_text": "$1250.00 REAL",
        "slider_style": "width: 85.5px; background-color: rgb(74, 222, 128); transform: translateX(0px);",
        "demo_switch_text": "DEMO",
        "real_switch_text": "REAL",
        "is_demo_active": False,
        "is_real_active": True
    }

    is_safe, details = await trader.verify_demo_mode(mock_page)
    assert is_safe is False

@pytest.mark.asyncio
async def test_verify_demo_mode_fails_when_demo_missing_from_balance():
    trader = ExpertOptionTrader()
    mock_page = AsyncMock()
    mock_page.evaluate.return_value = {
        "balance_text": "$10000.00",
        "slider_style": "transform: translateX(85.5px);",
        "demo_switch_text": "DEMO",
        "real_switch_text": "REAL",
        "is_demo_active": True,
        "is_real_active": False
    }

    is_safe, details = await trader.verify_demo_mode(mock_page)
    # Fails because 'DEMO' is missing from balance_text
    assert is_safe is False

@pytest.mark.asyncio
async def test_execute_trade_raises_safety_abort_on_unsafe_state():
    trader = ExpertOptionTrader()
    
    with patch.object(trader, "verify_demo_mode", new_callable=AsyncMock) as mock_verify, \
         patch.object(trader, "dismiss_overlays", new_callable=AsyncMock):
        mock_verify.return_value = (False, {"is_real_active": True, "balance_text": "$5000 REAL"})
        
        # Using a mock browser context
        with patch("scraper.async_playwright") as mock_pw:
            mock_browser = AsyncMock()
            mock_context = AsyncMock()
            mock_page = AsyncMock()
            
            mock_pw.return_value.__aenter__.return_value.chromium.launch.return_value = mock_browser
            mock_browser.new_context.return_value = mock_context
            mock_context.new_page.return_value = mock_page
            
            with pytest.raises(SafetyAbortException) as exc_info:
                await trader.execute_trade(decision_override="buy")
            
            assert "FATAL SAFETY ABORT" in str(exc_info.value)
