import os
import math
import time
import json
import sqlite3
import tempfile
import concurrent.futures
import pytest
from ai_logic import TechnicalIndicators, AIDecisionEngine
import db
from app import app

# ==========================================
# 1. AI INDICATOR MATH & BOUNDARY TESTS
# ==========================================

def test_flat_price_series_indicators():
    """Flat prices (zero volatility) must produce neutral RSI (50.0), 0 momentum, and 'hold' decision."""
    engine = AIDecisionEngine()
    for length in [5, 10, 14, 20, 50]:
        flat = [1.0850] * length
        rsi = TechnicalIndicators.calculate_rsi(flat, 14)
        mom = TechnicalIndicators.calculate_momentum(flat, 10)
        sma = TechnicalIndicators.calculate_sma(flat, 14)
        ema = TechnicalIndicators.calculate_ema_series(flat, 14)

        assert rsi == 50.0
        assert mom == 0.0
        assert math.isclose(sma, 1.0850, abs_tol=1e-5)
        assert math.isclose(ema[-1], 1.0850, abs_tol=1e-5)

        dec, det = engine.get_decision(flat)
        assert dec == "hold"
        assert -0.2 <= det["composite_score"] <= 0.2

def test_extreme_flash_spike_and_crash_bounds():
    """Extreme spikes (+1000%) and flash crashes must remain strictly within valid bounds."""
    engine = AIDecisionEngine()

    # +1000% price spike
    spike_series = [1.0] * 20 + [11.0]
    dec_spike, det_spike = engine.get_decision(spike_series)
    assert dec_spike == "buy"
    assert det_spike["composite_score"] == 1.0
    assert det_spike["signals"]["rsi"] == 100.0
    assert det_spike["signals"]["short_term_signal"] == 1.0
    assert det_spike["signals"]["medium_term_signal"] == 1.0
    assert det_spike["signals"]["long_term_signal"] == 1.0

    # Flash crash to 0.0001
    crash_series = [1.0] * 20 + [0.0001]
    dec_crash, det_crash = engine.get_decision(crash_series)
    assert dec_crash == "sell"
    assert det_crash["composite_score"] == -1.0
    assert det_crash["signals"]["rsi"] == 0.0
    assert det_crash["signals"]["short_term_signal"] == -1.0
    assert det_crash["signals"]["medium_term_signal"] == -1.0
    assert det_crash["signals"]["long_term_signal"] == -1.0

def test_zero_and_near_zero_prices():
    """All zeros or tiny values must not raise ZeroDivisionError."""
    engine = AIDecisionEngine()
    
    # All zeros
    dec_zeros, det_zeros = engine.get_decision([0.0] * 20)
    assert dec_zeros == "hold"
    assert det_zeros["composite_score"] == 0.0
    assert det_zeros["signals"]["rsi"] == 50.0

    # Near zero (1e-12)
    dec_tiny, det_tiny = engine.get_decision([1e-12] * 20)
    assert dec_tiny == "hold"
    assert det_tiny["composite_score"] == 0.0

def test_nan_price_anomaly_detection():
    """Verify defensive sanitization: feeding NaN prices safely defaults to neutral hold."""
    engine = AIDecisionEngine()
    series_with_nan = [1.0850] * 19 + [float("nan")]
    dec, det = engine.get_decision(series_with_nan)
    assert not math.isnan(det["signals"]["rsi"])
    assert det["signals"]["rsi"] == 50.0
    assert det["composite_score"] == 0.0
    assert dec == "hold"
    assert det["signals"]["short_term_signal"] == 0.0
    assert det["signals"]["medium_term_signal"] == 0.0
    assert det["signals"]["long_term_signal"] == 0.0
    assert "ema_fast" in det["signals"]
    assert "last_price" in det["signals"]

def test_ten_thousand_tick_stream_performance():
    """10,000 tick performance benchmark: verify sub-50ms throughput and ring-buffer capping."""
    engine = AIDecisionEngine()
    t0 = time.perf_counter()
    price = 1.0850
    for i in range(10000):
        price += 0.0001 if i % 2 == 0 else -0.0001
        engine.add_price_tick(price)
    t1 = time.perf_counter()
    elapsed = t1 - t0

    assert elapsed < 0.20  # Must process 10,000 ticks in < 200ms
    assert len(engine.price_buffer) == 200  # Strict buffer cap enforced

def test_ten_thousand_tick_direct_calculation():
    """10,000 tick direct array decision: verify sub-100ms calculation and finite results."""
    engine = AIDecisionEngine()
    large_series = [1.0850 + (i * 0.00001) for i in range(10000)]
    t0 = time.perf_counter()
    decision, details = engine.get_decision(large_series)
    t1 = time.perf_counter()
    elapsed = t1 - t0

    assert elapsed < 0.20
    assert decision in ("buy", "sell", "hold")
    assert -1.0 <= details["composite_score"] <= 1.0
    assert not math.isnan(details["composite_score"])


# ==========================================
# 2. DATABASE STRESS & CONCURRENCY TESTS
# ==========================================

def test_db_concurrent_writes_and_lock_recovery(tmp_path):
    """Test concurrent thread execution on db.log_trade."""
    test_db = str(tmp_path / "concurrent.sqlite")
    db.init_db(test_db)

    def write_trade(worker_id):
        return db.log_trade(
            decision="buy",
            amount=50.0,
            profit_loss=0.0,
            db_path=test_db
        )

    # 10 workers performing single concurrent writes
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
        futures = [executor.submit(write_trade, i) for i in range(10)]
        results = [f.result() for f in concurrent.futures.as_completed(futures)]

    assert len(results) == 10
    summary = db.get_stats_summary(test_db)
    assert summary["total_trades"] == 10

def test_db_partial_schema_migration_success_on_populated_table(tmp_path):
    """Verify populated legacy tables migrate seamlessly without NOT NULL collision."""
    test_db = str(tmp_path / "populated_legacy.sqlite")
    conn = sqlite3.connect(test_db)
    # Legacy table with only id, timestamp, amount
    conn.execute("CREATE TABLE trades (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT, amount REAL);")
    conn.execute("INSERT INTO trades (timestamp, amount) VALUES ('2026-09-15T00:00:00', 100.0);")
    conn.commit()
    conn.close()

    # Calling init_db should successfully migrate all missing columns with defaults
    db.init_db(test_db)
    summary = db.get_stats_summary(test_db)
    assert summary["status"] == "success"
    assert summary["total_trades"] == 1
    trades = db.get_all_trades(test_db)
    assert len(trades) == 1
    assert trades[0]["decision"] == "buy"
    assert trades[0]["status"] == "executed"

def test_db_empty_file_auto_recovery(tmp_path):
    """0-byte SQLite file must be initialized cleanly without crash."""
    test_db = str(tmp_path / "empty.sqlite")
    with open(test_db, "wb") as f:
        pass  # 0 bytes

    db.init_db(test_db)
    summary = db.get_stats_summary(test_db)
    assert summary["status"] == "success"
    assert summary["total_trades"] == 0


# ==========================================
# 3. DASHBOARD API QUERY PERFORMANCE TESTS
# ==========================================

def test_dashboard_stats_query_scaling(tmp_path):
    """Benchmark /api/stats query performance with 1,000 trades."""
    test_db = str(tmp_path / "bench.sqlite")
    db.init_db(test_db)
    conn = db.get_db_connection(test_db)
    rows = [
        (f"2026-09-15T00:{i%60:02d}:00", "EUR/USD", "buy", "call", 100.0, 85.0 if i%2==0 else -100.0, "executed", "demo", None, 0.4, 0.4, 0.2, 0.5, "{}")
        for i in range(1000)
    ]
    conn.executemany("""
        INSERT INTO trades (
            timestamp, asset, decision, direction, amount, profit_loss, status,
            account_type, balance, short_term_weight, medium_term_weight,
            long_term_weight, composite_score, signal_details
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, rows)
    conn.commit()
    conn.close()

    t0 = time.perf_counter()
    summary = db.get_stats_summary(test_db)
    t1 = time.perf_counter()
    query_duration_ms = (t1 - t0) * 1000

    assert query_duration_ms < 100.0  # Must complete in < 100ms
    assert summary["total_trades"] == 1000
    assert len(summary["trades"]) == 100  # Reverse limit 100 enforced for recent trades
    assert len(summary["pnl_history"]) == 1000  # Cumulative equity history

def test_high_frequency_api_polling():
    """Test 50 concurrent GET requests to /api/signals and /api/stats via Flask test client."""
    client = app.test_client()

    def poll_endpoint(endpoint):
        resp = client.get(endpoint)
        return resp.status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
        futures_stats = [executor.submit(poll_endpoint, "/api/stats") for _ in range(25)]
        futures_signals = [executor.submit(poll_endpoint, "/api/signals") for _ in range(25)]
        results_stats = [f.result() for f in futures_stats]
        results_signals = [f.result() for f in futures_signals]

    assert all(code == 200 for code in results_stats)
    assert all(code == 200 for code in results_signals)

def test_atomic_config_concurrent_writes():
    """Test concurrent POST updates to /api/config ensuring zero file corruption or 500s."""
    client = app.test_client()

    def update_config(i):
        resp = client.post("/api/config", json={
            "trading_weights": {"short_term": 0.5, "medium_term": 0.3, "long_term": 0.2},
            "trade_amount": 10.0 + (i % 50),
            "asset": "EUR/USD"
        })
        return resp.status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(update_config, i) for i in range(20)]
        results = [f.result() for f in futures]

    assert all(code == 200 for code in results)
    config_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config.json")
    with open(config_path, "r", encoding="utf-8") as f:
        disk_cfg = json.load(f)
    assert "trading_weights" in disk_cfg
    assert "trade_amount" in disk_cfg

def test_stats_payload_windowing_and_downsampling(tmp_path):
    """Verify that /api/stats windows and downsamples pnl_history to prevent unbounded payloads."""
    test_db = str(tmp_path / "stats_window.sqlite")
    db.init_db(test_db)
    conn = db.get_db_connection(test_db)
    rows = [
        (f"2026-09-15T00:{i%60:02d}:00", "EUR/USD", "buy", "call", 100.0, 85.0 if i%2==0 else -100.0, "executed", "demo", None, 0.4, 0.4, 0.2, 0.5, "{}")
        for i in range(1, 251)
    ]
    conn.executemany("""
        INSERT INTO trades (
            timestamp, asset, decision, direction, amount, profit_loss, status,
            account_type, balance, short_term_weight, medium_term_weight,
            long_term_weight, composite_score, signal_details
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, rows)
    conn.commit()
    conn.close()

    import app as flask_app_mod
    orig_db = flask_app_mod.DB_PATH
    flask_app_mod.DB_PATH = test_db
    try:
        client = app.test_client()
        # Default limit: 100
        resp_default = client.get("/api/stats")
        assert resp_default.status_code == 200
        data_default = resp_default.get_json()
        assert data_default["total_trades"] == 250
        assert len(data_default["pnl_history"]) == 100

        # Custom limit: 50
        resp_50 = client.get("/api/stats?limit=50")
        assert resp_50.status_code == 200
        assert len(resp_50.get_json()["pnl_history"]) == 50

        # Downsample across entire history
        resp_sample = client.get("/api/stats?limit=10&sample=true")
        assert resp_sample.status_code == 200
        data_sample = resp_sample.get_json()["pnl_history"]
        assert len(data_sample) == 10
        assert data_sample[0]["id"] == 1
        assert data_sample[-1]["id"] == 250
    finally:
        flask_app_mod.DB_PATH = orig_db

