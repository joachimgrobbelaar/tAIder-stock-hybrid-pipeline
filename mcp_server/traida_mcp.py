#!/usr/bin/env python3
"""trAIda.io Universal MCP Server — connects any Antigravity or trading agent to trAIda.io."""

import json
import os
from typing import Any, Dict, Optional

import requests
from mcp.server.fastmcp import FastMCP

TRAIDA_BASE_URL = os.environ.get("TRAIDA_BASE_URL", "http://16.28.75.150").rstrip("/")
mcp = FastMCP("traida-mcp")


def _get(path: str, params: Optional[Dict[str, Any]] = None) -> str:
    r = requests.get(f"{TRAIDA_BASE_URL}{path}", params=params, timeout=20)
    r.raise_for_status()
    return json.dumps(r.json(), indent=2)


def _post(path: str, payload: Optional[Dict[str, Any]] = None) -> str:
    r = requests.post(f"{TRAIDA_BASE_URL}{path}", json=payload or {}, timeout=25)
    r.raise_for_status()
    return json.dumps(r.json(), indent=2)


@mcp.tool()
def traida_health() -> str:
    """Check trAIda.io live health, demo-mode enforcement, and database status."""
    return _get("/api/health")


@mcp.tool()
def traida_get_hybrid_signal(asset: str = "AAPL", live: bool = False) -> str:
    """Evaluate all enabled color-coded engines (Classic TA, Wilder/SMC, Lexicon Decay, Hybrid News Vector ΔS, SEC EDGAR) for an asset."""
    return _get("/api/hybrid", params={"asset": asset.upper(), "live": "1" if live else "0"})


@mcp.tool()
def traida_get_signals(asset: str = "AAPL") -> str:
    """Fetch combined multi-timeframe technical signals and hybrid breakdown."""
    return _get("/api/signals", params={"asset": asset.upper()})


@mcp.tool()
def traida_get_stats(limit: int = 50) -> str:
    """Fetch cumulative PnL, win rate, total trades, and recent trade audit log."""
    return _get("/api/stats", params={"limit": limit})


@mcp.tool()
def traida_configure_engines(
    enabled_engines: Optional[Dict[str, bool]] = None,
    engine_weights: Optional[Dict[str, float]] = None,
    news_update_hours: Optional[int] = None,
    stock_update_hours: Optional[int] = None,
    hybrid_lag_hours: Optional[float] = None,
    daily_sentiment_weight: Optional[float] = None,
    asset: Optional[str] = None,
) -> str:
    """Toggle any subset of the 5 trAIda.io signal engines, adjust priority weights, or update news/stock cadence and hybrid lag."""
    payload: Dict[str, Any] = {}
    if enabled_engines is not None:
        payload["enabled_engines"] = enabled_engines
    if engine_weights is not None:
        payload["engine_weights"] = engine_weights
    if asset is not None:
        payload["asset"] = asset.upper()
    hp: Dict[str, Any] = {}
    if news_update_hours is not None:
        hp["news_update_hours"] = news_update_hours
    if stock_update_hours is not None:
        hp["stock_update_hours"] = stock_update_hours
    if hybrid_lag_hours is not None:
        hp["hybrid_lag_hours"] = hybrid_lag_hours
    if daily_sentiment_weight is not None:
        hp["daily_sentiment_weight"] = daily_sentiment_weight
    if hp:
        payload["hybrid_pipeline"] = hp
    return _post("/api/config", payload)


@mcp.tool()
def traida_sync_cloud() -> str:
    """Trigger an immediate AWS S3 Vectors / S3 snapshot and Hugging Face mirror bucket sync."""
    return _post("/api/hybrid/sync", {})


@mcp.tool()
def traida_get_billing_plans() -> str:
    """Retrieve trAIda.io Free + 3 Paid Paystack (Squigl) tiers, prepaid credit top-up packs, and T&C summary."""
    return _get("/api/billing/plans")


@mcp.tool()
def traida_get_docs() -> str:
    """Retrieve the full trAIda.io tutorial, engine reference, and REST API documentation."""
    return _get("/api/docs")


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
