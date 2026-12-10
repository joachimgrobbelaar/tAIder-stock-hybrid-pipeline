import os
import sqlite3
import tempfile
import pytest
import db

@pytest.fixture
def temp_db():
    with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as f:
        db_path = f.name
    yield db_path
    if os.path.exists(db_path):
        os.remove(db_path)

def test_init_db_creates_tables(temp_db):
    db.init_db(temp_db)
    conn = db.get_db_connection(temp_db)
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='trades';")
    assert cursor.fetchone() is not None

    cursor.execute("PRAGMA table_info(trades);")
    columns = {row["name"] for row in cursor.fetchall()}
    expected_cols = {
        "id", "timestamp", "asset", "decision", "direction", "amount",
        "profit_loss", "status", "account_type", "balance",
        "short_term_weight", "medium_term_weight", "long_term_weight",
        "composite_score", "signal_details"
    }
    assert expected_cols.issubset(columns)
    conn.close()

def test_log_trade_inserts_record(temp_db):
    trade_id = db.log_trade(
        decision="buy",
        amount=50.0,
        status="executed",
        profit_loss=42.5,
        asset="EUR/USD",
        direction="call",
        account_type="demo",
        balance="$10000.00 DEMO",
        short_term_weight=0.5,
        medium_term_weight=0.3,
        long_term_weight=0.2,
        composite_score=0.45,
        signal_details={"rsi": 65.2},
        db_path=temp_db
    )
    assert trade_id > 0

    trades = db.get_all_trades(db_path=temp_db)
    assert len(trades) == 1
    t = trades[0]
    assert t["id"] == trade_id
    assert t["decision"] == "buy"
    assert t["direction"] == "call"
    assert t["amount"] == 50.0
    assert t["profit_loss"] == 42.5
    assert t["account_type"] == "demo"
    assert t["composite_score"] == 0.45

def test_get_stats_summary_calculations(temp_db):
    # Log one win and one loss
    db.log_trade(decision="buy", amount=100.0, status="executed", profit_loss=85.0, db_path=temp_db)
    db.log_trade(decision="sell", amount=100.0, status="executed", profit_loss=-100.0, db_path=temp_db)
    
    summary = db.get_stats_summary(temp_db)
    assert summary["status"] == "success"
    assert summary["total_trades"] == 2
    assert summary["total_profit"] == -15.0
    assert summary["win_rate"] == 50.0
    assert summary["demo_mode"] is True
    assert len(summary["pnl_history"]) == 2
    assert summary["pnl_history"][0]["cumulative_pnl"] == 85.0
    assert summary["pnl_history"][1]["cumulative_pnl"] == -15.0

def test_schema_migration_adds_missing_columns(temp_db):
    # Create legacy table with fewer columns
    conn = sqlite3.connect(temp_db)
    conn.execute("""
    CREATE TABLE trades (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT,
        decision TEXT,
        amount REAL,
        profit_loss REAL,
        status TEXT
    );
    """)
    conn.commit()
    conn.close()

    # Call init_db which should perform migration
    db.init_db(temp_db)
    conn = db.get_db_connection(temp_db)
    cursor = conn.cursor()
    cursor.execute("PRAGMA table_info(trades);")
    migrated_cols = {row["name"] for row in cursor.fetchall()}
    conn.close()

    assert "composite_score" in migrated_cols
    assert "signal_details" in migrated_cols
    assert "account_type" in migrated_cols
