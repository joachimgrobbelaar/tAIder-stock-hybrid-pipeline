import os
import sqlite3
import json
import threading
from datetime import datetime
from typing import Optional, Dict, Any, List, Set

DEFAULT_DB_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "database.sqlite"))

_initialized_dbs: Set[str] = set()
_init_lock = threading.RLock()
_initialized: bool = False

MIGRATION_DEFAULTS = {
    "timestamp": "DEFAULT ''",
    "asset": "DEFAULT 'EUR/USD'",
    "decision": "DEFAULT 'buy'",
    "amount": "DEFAULT 0.0",
    "profit_loss": "DEFAULT 0.0",
    "status": "DEFAULT 'executed'",
    "account_type": "DEFAULT 'demo'",
}

REQUIRED_COLUMNS = {
    "id": "INTEGER PRIMARY KEY AUTOINCREMENT",
    "timestamp": "TEXT NOT NULL",
    "asset": "TEXT DEFAULT 'EUR/USD'",
    "decision": "TEXT NOT NULL",
    "direction": "TEXT",
    "amount": "REAL NOT NULL",
    "profit_loss": "REAL DEFAULT 0.0",
    "status": "TEXT NOT NULL",
    "account_type": "TEXT DEFAULT 'demo'",
    "balance": "TEXT",
    "short_term_weight": "REAL",
    "medium_term_weight": "REAL",
    "long_term_weight": "REAL",
    "composite_score": "REAL",
    "signal_details": "TEXT"
}

def get_db_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    target_path = db_path or DEFAULT_DB_PATH
    conn = sqlite3.connect(target_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000;")
    return conn

def _ensure_db_initialized(db_path: Optional[str] = None) -> None:
    target_path = os.path.abspath(db_path or DEFAULT_DB_PATH)
    if target_path not in _initialized_dbs:
        with _init_lock:
            if target_path not in _initialized_dbs:
                init_db(target_path)

def init_db(db_path: Optional[str] = None) -> None:
    global _initialized
    target_path = os.path.abspath(db_path or DEFAULT_DB_PATH)
    with _init_lock:
        conn = get_db_connection(target_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        cursor = conn.cursor()
        
        # Create table if not exists with primary baseline schema
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            asset TEXT DEFAULT 'EUR/USD',
            decision TEXT NOT NULL,
            direction TEXT,
            amount REAL NOT NULL,
            profit_loss REAL DEFAULT 0.0,
            status TEXT NOT NULL,
            account_type TEXT DEFAULT 'demo',
            balance TEXT,
            short_term_weight REAL,
            medium_term_weight REAL,
            long_term_weight REAL,
            composite_score REAL,
            signal_details TEXT
        );
        """)
        conn.commit()

        # Schema migration: check for missing columns in case of existing legacy table
        cursor.execute("PRAGMA table_info(trades);")
        existing_cols = {row["name"] for row in cursor.fetchall()}

        for col_name, col_def in REQUIRED_COLUMNS.items():
            if col_name == "id":
                continue
            if col_name not in existing_cols:
                # Strip constraints like PRIMARY KEY and NOT NULL for ALTER TABLE ADD COLUMN
                clean_def = col_def.replace("PRIMARY KEY AUTOINCREMENT", "").replace("NOT NULL", "").strip()
                if "DEFAULT" not in clean_def.upper() and col_name in MIGRATION_DEFAULTS:
                    clean_def = f"{clean_def} {MIGRATION_DEFAULTS[col_name]}"
                cursor.execute(f"ALTER TABLE trades ADD COLUMN {col_name} {clean_def};")
                
        conn.commit()
        conn.close()
        _initialized_dbs.add(target_path)
        _initialized = True

def log_trade(
    decision: str,
    amount: float,
    status: str = "executed",
    profit_loss: float = 0.0,
    asset: str = "EUR/USD",
    direction: Optional[str] = None,
    account_type: str = "demo",
    balance: Optional[str] = None,
    short_term_weight: Optional[float] = None,
    medium_term_weight: Optional[float] = None,
    long_term_weight: Optional[float] = None,
    composite_score: Optional[float] = None,
    signal_details: Optional[Any] = None,
    db_path: Optional[str] = None
) -> int:
    _ensure_db_initialized(db_path)
    conn = get_db_connection(db_path)
    cursor = conn.cursor()

    if direction is None:
        direction = "call" if decision.lower() == "buy" else ("put" if decision.lower() == "sell" else "hold")

    if isinstance(signal_details, (dict, list)):
        signal_details_str = json.dumps(signal_details)
    else:
        signal_details_str = str(signal_details) if signal_details is not None else None

    timestamp_str = datetime.now().isoformat()

    cursor.execute("""
    INSERT INTO trades (
        timestamp, asset, decision, direction, amount, profit_loss, status,
        account_type, balance, short_term_weight, medium_term_weight,
        long_term_weight, composite_score, signal_details
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        timestamp_str, asset, decision, direction, amount, profit_loss, status,
        account_type, balance, short_term_weight, medium_term_weight,
        long_term_weight, composite_score, signal_details_str
    ))
    conn.commit()
    trade_id = cursor.lastrowid
    conn.close()
    return trade_id

def get_all_trades(db_path: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    _ensure_db_initialized(db_path)
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM trades ORDER BY id DESC LIMIT ?", (limit,))
    rows = cursor.fetchall()
    trades = [dict(row) for row in rows]
    conn.close()
    return trades

def get_stats_summary(db_path: Optional[str] = None) -> Dict[str, Any]:
    _ensure_db_initialized(db_path)
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    
    # Chronological order for calculating cumulative equity curve
    cursor.execute("SELECT * FROM trades ORDER BY id ASC")
    rows = cursor.fetchall()
    conn.close()

    total_trades = len(rows)
    total_profit = sum(r["profit_loss"] for r in rows if r["profit_loss"] is not None)
    
    # Completed/settled trades
    completed_trades = [r for r in rows if r["profit_loss"] is not None and r["status"] in ("executed", "settled", "closed")]
    winning_trades = [r for r in completed_trades if r["profit_loss"] > 0]
    win_rate = (len(winning_trades) / len(completed_trades) * 100.0) if completed_trades else 0.0

    cumulative = 0.0
    pnl_history = []
    for r in rows:
        pnl = r["profit_loss"] if r["profit_loss"] is not None else 0.0
        cumulative += pnl
        pnl_history.append({
            "id": r["id"],
            "timestamp": r["timestamp"],
            "profit_loss": pnl,
            "cumulative_pnl": round(cumulative, 2)
        })

    # Return trades in reverse chronological order for table display
    trades_desc = [dict(r) for r in reversed(rows[-100:])]

    return {
        "status": "success",
        "total_trades": total_trades,
        "total_profit": round(total_profit, 2),
        "win_rate": round(win_rate, 2),
        "demo_mode": True,
        "trades": trades_desc,
        "pnl_history": pnl_history
    }
