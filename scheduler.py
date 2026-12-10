import time
import schedule
import asyncio
import json
import os
import tempfile
from datetime import datetime
from scraper import ExpertOptionTrader
from ai_logic import AIDecisionEngine

CONFIG_PATH = "/home/m/tAIder_agent/config.json"
SCHEDULE_STATE_PATH = "/home/m/tAIder_agent/schedule_state.json"

def _atomic_write_schedule_state(state):
    dir_name = os.path.dirname(SCHEDULE_STATE_PATH)
    temp_file = tempfile.NamedTemporaryFile("w", dir=dir_name, delete=False, encoding="utf-8")
    temp_path = temp_file.name
    try:
        json.dump(state, temp_file, indent=4)
        temp_file.flush()
        os.fsync(temp_file.fileno())
        temp_file.close()
        os.replace(temp_path, SCHEDULE_STATE_PATH)
    except Exception:
        if os.path.exists(temp_path):
            os.remove(temp_path)

def update_schedule_state():
    upcoming = []
    for job in schedule.get_jobs():
        if job.next_run:
            tags = list(job.tags) if job.tags else []
            upcoming.append({
                "asset": tags[0] if len(tags) > 0 else "Unknown",
                "interval_min": tags[1] if len(tags) > 1 else 0,
                "next_run": job.next_run.isoformat()
            })
    _atomic_write_schedule_state({"upcoming_trades": sorted(upcoming, key=lambda x: x["next_run"])})

def job(asset_category, asset_name):
    print(f"[{datetime.now().isoformat()}] Starting scheduled job for {asset_category}: {asset_name}...")
    
    engine = AIDecisionEngine(config_path=CONFIG_PATH)
    decision, stats = engine.make_decision()
    print(f"AI Decision ({asset_name}): {decision}")
    
    if decision in ["buy", "sell"]:
        # Pass the asset to the scraper so it knows what to trade
        trader = ExpertOptionTrader(config_path=CONFIG_PATH)
        # Note: Dynamic asset switching logic would be injected here in scraper.py
        result = asyncio.run(trader.trade(decision))
        
        if result:
            trade_info = result[0] if isinstance(result, list) else result
            engine.log_trade(decision, trade_info.get("amount", 29.0), trade_info.get("status", "executed"), 0.0)
    else:
        print(f"Holding position for {asset_name}. No trade executed.")
    
    # Update state after job runs to compute next runs
    update_schedule_state()

def main():
    with open(CONFIG_PATH, "r") as f:
        config = json.load(f)
        
    intervals = config.get("intervals_min", {"forex": 15, "crypto": 45, "stocks": 90})
    assets = config.get("assets", {"forex": "EUR/USD", "crypto": "BTC/USD", "stocks": "AAPL"})
    
    # Schedule the 3 interval tiers
    for category, interval in intervals.items():
        asset_name = assets.get(category, "EUR/USD")
        schedule.every(interval).minutes.do(job, asset_category=category, asset_name=asset_name).tag(category, interval)
        print(f"Scheduled {category} ({asset_name}) every {interval} minutes.")
        
    print("Scheduler running. Waiting for trigger times...")
    update_schedule_state()
    
    while True:
        schedule.run_pending()
        time.sleep(10)

if __name__ == "__main__":
    main()
