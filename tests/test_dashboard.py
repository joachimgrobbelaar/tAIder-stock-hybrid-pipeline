import os
import json
import tempfile
import pytest
from app import app
import db

@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client

def test_dashboard_index_renders(client):
    response = client.get("/")
    assert response.status_code == 200
    html = response.data.decode("utf-8")
    assert "STRICT DEMO MODE ENFORCED" in html
    assert "equityChart" in html
    assert "AI Multi-Timeframe Signals" in html

def test_api_health_endpoint(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    data = json.loads(response.data)
    assert data["status"] == "healthy"
    assert data["demo_mode"] is True

def test_api_stats_endpoint(client):
    response = client.get("/api/stats")
    assert response.status_code == 200
    data = json.loads(response.data)
    assert data["status"] == "success"
    assert "total_trades" in data
    assert "total_profit" in data
    assert "win_rate" in data
    assert "pnl_history" in data
    assert "trades" in data

def test_api_signals_endpoint(client):
    response = client.get("/api/signals")
    assert response.status_code == 200
    data = json.loads(response.data)
    assert data["status"] == "success"
    assert data["decision"] in ("buy", "sell", "hold")
    assert "composite_score" in data
    assert "signals" in data
    assert "weights" in data

def test_api_config_endpoint(client):
    # GET config
    response = client.get("/api/config")
    assert response.status_code == 200
    data = json.loads(response.data)
    assert "trading_weights" in data

    # POST new weights
    new_weights = {"short_term": 0.4, "medium_term": 0.4, "long_term": 0.2}
    post_resp = client.post("/api/config", json={"trading_weights": new_weights})
    assert post_resp.status_code == 200

    # Verify updated weights returned on subsequent GET
    get_resp = client.get("/api/config")
    assert get_resp.status_code == 200
    updated_data = json.loads(get_resp.data)
    assert updated_data["trading_weights"]["short_term"] == 0.4

def test_empty_database_does_not_crash(client):
    with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as f:
        empty_db_path = f.name
    try:
        db.init_db(empty_db_path)
        stats = db.get_stats_summary(empty_db_path)
        assert stats["status"] == "success"
        assert stats["total_trades"] == 0
        assert stats["total_profit"] == 0.0
        assert stats["win_rate"] == 0.0
        assert stats["trades"] == []
        assert stats["pnl_history"] == []
    finally:
        if os.path.exists(empty_db_path):
            os.remove(empty_db_path)
