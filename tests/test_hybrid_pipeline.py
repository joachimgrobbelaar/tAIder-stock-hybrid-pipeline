"""Tests for tAIder Stock Hybrid Pipeline engines, checkbox fusion, S3 Vectors adapter, and API."""

import json
import os
import tempfile
import pytest

from ai_logic import AIDecisionEngine
from app import app
from engines import ENGINE_REGISTRY
from engines.hybrid_news_vector import HybridNewsVectorEngine
from storage.s3_vector_store import S3VectorStore


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def test_engine_registry_has_five_unique_colors():
    assert len(ENGINE_REGISTRY) == 5
    colors = [v["color"] for v in ENGINE_REGISTRY.values()]
    assert len(set(colors)) == 5


def test_s3_vector_store_local_dedup_and_query():
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        cache_path = tf.name
    try:
        store = S3VectorStore(enable_aws=False, local_cache_path=cache_path)
        eng = HybridNewsVectorEngine(store=store)
        headlines = [
            {"title": "AAPL beats quarterly earnings forecast and raises guidance", "age_min": 20},
            {"title": "AAPL beats quarterly earnings forecast and raises guidance", "age_min": 25},
        ]
        res1 = eng.evaluate("AAPL", headlines=[headlines[0]], live_fetch=False)
        assert res1["score"] > 0.0
        assert res1["impact"] == "adding_value"
        assert res1["unique_articles"] == 1

        # Second identical headline should be deduplicated as reprint (>0.92 cosine)
        res2 = eng.evaluate("AAPL", headlines=[headlines[1]], live_fetch=False)
        assert res2["deduped_reprints"] == 1
        assert res2["unique_articles"] == 0
    finally:
        if os.path.exists(cache_path):
            os.remove(cache_path)


def test_checkbox_subset_selection_and_normalization():
    engine = AIDecisionEngine()
    engine.config["enabled_engines"] = {
        "classic_technical": True,
        "wilder_smc": False,
        "stocksight_lexicon": False,
        "hybrid_news_vector": False,
        "edgar_catalysts": False,
    }
    bullish = [100.0 + i * 0.5 for i in range(25)]
    decision, details = engine.get_hybrid_decision(asset="AAPL", market_data=bullish)
    assert details["active_engines"] == ["classic_technical"]
    assert decision == "buy"
    assert details["hybrid_score"] > 0.2
    assert len(details["legend"]) == 5


def test_api_hybrid_and_config_checkboxes(client):
    resp = client.get("/api/hybrid?asset=AAPL")
    assert resp.status_code == 200
    data = json.loads(resp.data)
    assert data["status"] == "success"
    assert len(data["legend"]) == 5
    assert "value_impact" in data

    # Toggle checkboxes via /api/config
    post_resp = client.post(
        "/api/config",
        json={
            "enabled_engines": {
                "classic_technical": True,
                "wilder_smc": True,
                "stocksight_lexicon": False,
                "hybrid_news_vector": True,
                "edgar_catalysts": False,
            },
            "hybrid_pipeline": {
                "news_update_hours": 3,
                "stock_update_hours": 6,
                "hybrid_lag_hours": 2.0,
                "daily_sentiment_weight": 0.3,
            },
        },
    )
    assert post_resp.status_code == 200
    cfg = json.loads(post_resp.data)["config"]
    assert cfg["enabled_engines"]["stocksight_lexicon"] is False
    assert cfg["hybrid_pipeline"]["stock_update_hours"] == 6

    # Restore all enabled
    client.post(
        "/api/config",
        json={
            "enabled_engines": {k: True for k in ENGINE_REGISTRY},
            "hybrid_pipeline": {"news_update_hours": 3, "stock_update_hours": 3, "hybrid_lag_hours": 1.5, "daily_sentiment_weight": 0.35},
        },
    )


def test_auth_terms_enforcement_and_billing_endpoints(client):
    # Sign up without accepting T&C must fail
    bad = client.post(
        "/api/auth/signup",
        json={"email": "test@trada.io", "password": "Password123", "terms_accepted": False},
    )
    assert bad.status_code == 400

    # Billing plans must expose Free + 3 paid tiers and 3 top-up packs
    plans = client.get("/api/billing/plans")
    assert plans.status_code == 200
    pdata = json.loads(plans.data)
    assert len(pdata["tiers"]) == 4
    assert len(pdata["topup_packs"]) == 3
    assert "Telemetry" in pdata["terms_summary"]

    # Auth providers must expose Google, Microsoft, Apple
    prov = client.get("/api/auth/providers")
    assert prov.status_code == 200
    prdata = json.loads(prov.data)
    for k in ("google", "microsoft", "apple"):
        assert k in prdata["providers"]

    # Telemetry & Preferences endpoints
    pref_res = client.post(
        "/api/user/preferences",
        json={"likes": ["AAPL", "NVDA"], "dislikes": ["TSLA"], "telemetry_consent": True},
    )
    assert pref_res.status_code == 200
    tel_res = client.post(
        "/api/telemetry",
        json={"event_type": "ticker_like", "payload": {"ticker": "AAPL"}},
    )
    assert tel_res.status_code == 200


def test_admin_accounts_get_institutional_tier_and_docs_endpoint(client):
    from services.aws_platform import TraidaPlatformService
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        store_path = tf.name
    try:
        svc = TraidaPlatformService(enable_aws=False, local_store_path=store_path)
        seeded = svc.seed_admin_accounts()
        emails = {u["email"]: u for u in seeded}
        for admin_email in ("eberd2000@gmail.com", "joachimgrobbelaar@gmail.com"):
            assert admin_email in emails
            assert emails[admin_email]["tier"] == "institutional"
            assert emails[admin_email]["role"] == "admin"
            assert emails[admin_email]["credits_balance"] == 25000
    finally:
        if os.path.exists(store_path):
            os.remove(store_path)

    docs_res = client.get("/api/docs")
    assert docs_res.status_code == 200
    ddata = json.loads(docs_res.data)
    assert "Quickstart Tutorial" in ddata["markdown"]
