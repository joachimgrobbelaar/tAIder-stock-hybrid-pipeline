"""SEC EDGAR Catalyst & Insider Signal Engine (#F43F5E)."""

import json
import os
import urllib.request
from typing import Any, Dict, Optional

USER_AGENT = os.environ.get(
    "SEC_EDGAR_USER_AGENT", "Joachim Grobbelaar (joachim@superintelligencesolutions.co.za)"
)

# Common ticker -> 10-digit CIK map for fast zero-extra-call lookups
COMMON_CIKS = {
    "AAPL": "0000320193",
    "MSFT": "0000789019",
    "NVDA": "0001045810",
    "GOOGL": "0001652044",
    "AMZN": "0001018724",
    "META": "0001326801",
    "TSLA": "0001318605",
}


def evaluate_edgar_catalysts(
    ticker: str,
    live_fetch: bool = False,
    recent_filings: Optional[list] = None,
) -> Dict[str, Any]:
    """Score recent SEC 8-K catalysts and Form 4 insider activity."""
    sym = ticker.upper().split("/")[0]
    filings = list(recent_filings) if recent_filings is not None else []

    if not filings and live_fetch and sym in COMMON_CIKS:
        cik = COMMON_CIKS[sym]
        url = f"https://data.sec.gov/submissions/CIK{cik}.json"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            recent = (data.get("filings") or {}).get("recent") or {}
            forms = recent.get("form", [])[:20]
            dates = recent.get("filingDate", [])[:20]
            for f_type, f_date in zip(forms, dates):
                filings.append({"form": f_type, "date": f_date})
        except Exception:
            pass

    if not filings:
        return {
            "score": 0.0,
            "form_8k_count": 0,
            "form_4_count": 0,
            "catalyst_status": "quiet",
            "color": "#F43F5E",
        }

    f8k = sum(1 for f in filings if str(f.get("form", "")).startswith("8-K"))
    f4_buy = sum(1 for f in filings if f.get("form") == "4" and f.get("action") == "buy")
    f4_sell = sum(1 for f in filings if f.get("form") == "4" and f.get("action") == "sell")
    f4_total = sum(1 for f in filings if str(f.get("form", "")) == "4")

    # Insider buys strongly positive, heavy 8-K cluster increases volatility bias
    raw = 0.0
    if f4_buy or f4_sell:
        raw += 0.6 * ((f4_buy - f4_sell) / max(1, f4_buy + f4_sell))
    if f8k > 0:
        raw += min(0.3, 0.1 * f8k) if raw >= 0 else -min(0.3, 0.1 * f8k)

    score = round(max(-1.0, min(1.0, raw)), 4)
    status = "high_catalyst" if f8k >= 2 else ("active" if (f8k + f4_total) > 0 else "quiet")
    return {
        "score": score,
        "form_8k_count": f8k,
        "form_4_count": f4_total,
        "catalyst_status": status,
        "color": "#F43F5E",
    }
