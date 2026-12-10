import os
import json
import sqlite3
import threading
import tempfile
from flask import Flask, render_template, jsonify, request, session
import db
from ai_logic import AIDecisionEngine
from engines import ENGINE_REGISTRY
from storage.hf_bucket_sync import sync_file_to_hf_bucket
from services.aws_platform import (
    TraidaPlatformService,
    PRICING_TIERS,
    CREDIT_TOPUP_PACKS,
    TERMS_VERSION,
    TERMS_SUMMARY,
)
from services.paystack_service import PaystackSquiglService

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
DB_PATH = os.path.join(BASE_DIR, "database.sqlite")
CONFIG_LOCK = threading.Lock()
DEFAULT_PNL_LIMIT = 100

# Ensure database and table are initialized on startup
db.init_db(DB_PATH)

app = Flask(__name__, template_folder=os.path.join(BASE_DIR, "templates"))
app.secret_key = os.environ.get("TRAIDA_SESSION_SECRET", os.urandom(32))
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)
decision_engine = AIDecisionEngine(config_path=CONFIG_PATH, db_path=DB_PATH)
platform_service = TraidaPlatformService()
paystack_service = PaystackSquiglService()


def _current_user_id() -> str:
    return session.get("user_id") or request.headers.get("X-Traida-User") or "guest-demo"

def _atomic_write_config(cfg: dict, target_path: str = CONFIG_PATH) -> None:
    """Atomically writes dictionary to JSON file via temp file in same directory and os.replace."""
    dir_name = os.path.dirname(target_path)
    temp_file = tempfile.NamedTemporaryFile("w", dir=dir_name, delete=False, encoding="utf-8")
    temp_path = temp_file.name
    try:
        json.dump(cfg, temp_file, indent=4)
        temp_file.flush()
        os.fsync(temp_file.fileno())
        temp_file.close()
        os.replace(temp_path, target_path)
    except Exception:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass
        raise

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/stats")
def stats():
    try:
        summary = db.get_stats_summary(DB_PATH)
        # Payload optimization: cap pnl_history to recent data points (default: 100) or downsample across timeline
        limit = request.args.get("limit", default=DEFAULT_PNL_LIMIT, type=int)
        sample = request.args.get("sample", "").lower() in ("true", "1", "yes")
        pnl = summary.get("pnl_history", [])

        if limit > 0 and len(pnl) > limit:
            if sample and limit > 1:
                step = (len(pnl) - 1) / (limit - 1)
                summary["pnl_history"] = [pnl[round(i * step)] for i in range(limit)]
            else:
                summary["pnl_history"] = pnl[-limit:]

        return jsonify(summary)
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e),
            "total_trades": 0,
            "total_profit": 0.0,
            "win_rate": 0.0,
            "demo_mode": True,
            "trades": [],
            "pnl_history": []
        }), 500

@app.route("/api/signals")
def signals():
    try:
        asset = request.args.get("asset")
        live = request.args.get("live", "").lower() in ("1", "true", "yes")
        decision, details = decision_engine.get_decision()
        hybrid_decision, hybrid_details = decision_engine.get_hybrid_decision(
            asset=asset, live_fetch=live
        )
        return jsonify({
            "status": "success",
            "decision": decision,
            "composite_score": details.get("composite_score", 0.0),
            "weights": details.get("weights", {}),
            "signals": details.get("signals", {}),
            "threshold": details.get("threshold", 0.2),
            "hybrid_decision": hybrid_decision,
            "hybrid": hybrid_details,
            "engine_registry": ENGINE_REGISTRY,
        })
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route("/api/hybrid", methods=["GET", "POST"])
def hybrid_eval():
    try:
        payload = request.get_json(silent=True) or {} if request.method == "POST" else {}
        asset = payload.get("asset") or request.args.get("asset")
        live = bool(payload.get("live")) or request.args.get("live", "").lower() in ("1", "true", "yes")
        headlines = payload.get("headlines")
        decision, details = decision_engine.get_hybrid_decision(
            asset=asset, headlines=headlines, live_fetch=live
        )
        return jsonify({"status": "success", "decision": decision, **details})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route("/api/hybrid/sync", methods=["POST"])
def hybrid_sync():
    try:
        _, details = decision_engine.get_hybrid_decision(live_fetch=True)
        s3_res = decision_engine.vector_store.put_snapshot("snapshots/latest_dashboard_signal.json", details)
        hf_res = sync_file_to_hf_bucket(CONFIG_PATH, "config/config.json")
        return jsonify({"status": "success", "s3": s3_res, "hf_bucket": hf_res, "snapshot": details})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route("/api/config", methods=["GET", "POST"])
def config_api():
    if request.method == "GET":
        try:
            with CONFIG_LOCK:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
            return jsonify(cfg)
        except Exception as e:
            return jsonify({"status": "error", "message": str(e)}), 500

    elif request.method == "POST":
        try:
            data = request.get_json(force=True)
            with CONFIG_LOCK:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    cfg = json.load(f)

                if "trading_weights" in data:
                    cfg["trading_weights"] = data["trading_weights"]
                if "trade_amount" in data:
                    cfg["trade_amount"] = float(data["trade_amount"])
                if "asset" in data:
                    cfg["asset"] = str(data["asset"])
                if "enabled_engines" in data and isinstance(data["enabled_engines"], dict):
                    cfg.setdefault("enabled_engines", {}).update(
                        {k: bool(v) for k, v in data["enabled_engines"].items() if k in ENGINE_REGISTRY}
                    )
                if "engine_weights" in data and isinstance(data["engine_weights"], dict):
                    cfg.setdefault("engine_weights", {}).update(
                        {k: float(v) for k, v in data["engine_weights"].items() if k in ENGINE_REGISTRY}
                    )
                if "hybrid_pipeline" in data and isinstance(data["hybrid_pipeline"], dict):
                    hp = cfg.setdefault("hybrid_pipeline", {})
                    for key in ("news_update_hours", "stock_update_hours"):
                        if key in data["hybrid_pipeline"]:
                            hp[key] = max(1, int(data["hybrid_pipeline"][key]))
                    for key in ("hybrid_lag_hours", "daily_sentiment_weight"):
                        if key in data["hybrid_pipeline"]:
                            hp[key] = float(data["hybrid_pipeline"][key])
                    if "watchlist" in data["hybrid_pipeline"] and isinstance(data["hybrid_pipeline"]["watchlist"], list):
                        hp["watchlist"] = [str(x).upper() for x in data["hybrid_pipeline"]["watchlist"]]

                _atomic_write_config(cfg, CONFIG_PATH)
                decision_engine.reload_config()

            return jsonify({"status": "success", "config": cfg})
        except Exception as e:
            return jsonify({"status": "error", "message": str(e)}), 400

@app.route("/api/auth/providers")
def auth_providers():
    redirect_uri = request.args.get("redirect_uri") or f"{request.host_url.rstrip('/')}/auth/callback"
    return jsonify({"status": "success", **platform_service.get_oauth_providers(redirect_uri)})


@app.route("/api/auth/signup", methods=["POST"])
def auth_signup():
    data = request.get_json(force=True, silent=True) or {}
    res = platform_service.sign_up(
        email=data.get("email", ""),
        password=data.get("password", ""),
        terms_accepted=bool(data.get("terms_accepted", False)),
        telemetry_consent=bool(data.get("telemetry_consent", True)),
        display_name=data.get("display_name", ""),
    )
    if res.get("status") == "success":
        user = res["user"]
        session["user_id"] = user["user_id"]
        session["email"] = user["email"]
        return jsonify(res), 200
    return jsonify(res), 400


@app.route("/api/auth/confirm", methods=["POST"])
def auth_confirm():
    data = request.get_json(force=True, silent=True) or {}
    res = platform_service.confirm_sign_up(data.get("email", ""), data.get("code", ""))
    return jsonify(res), (200 if res.get("status") == "success" else 400)


@app.route("/api/auth/login", methods=["POST"])
def auth_login():
    data = request.get_json(force=True, silent=True) or {}
    res = platform_service.sign_in(data.get("email", ""), data.get("password", ""))
    if res.get("status") == "success":
        user = res["user"]
        session["user_id"] = user["user_id"]
        session["email"] = user["email"]
        return jsonify(res), 200
    return jsonify(res), 401


@app.route("/api/auth/logout", methods=["POST"])
def auth_logout():
    session.clear()
    return jsonify({"status": "success"})


@app.route("/api/auth/me")
def auth_me():
    uid = _current_user_id()
    user = platform_service.get_user(uid)
    prefs = platform_service.get_preferences(uid)
    return jsonify({
        "status": "success",
        "authenticated": bool(session.get("user_id")),
        "user": user or {"user_id": uid, "email": "guest@trada.io", "display_name": "Guest", "tier": "free", "credits_balance": 100, "telemetry_consent": True},
        "preferences": prefs,
    })


@app.route("/auth/callback")
def auth_callback():
    code = request.args.get("code", "")
    return render_template("index.html", oauth_code=code)


@app.route("/api/user/preferences", methods=["GET", "POST"])
def user_preferences():
    uid = _current_user_id()
    if request.method == "GET":
        return jsonify({"status": "success", "preferences": platform_service.get_preferences(uid)})
    data = request.get_json(force=True, silent=True) or {}
    res = platform_service.save_preferences(uid, data)
    return jsonify(res)


@app.route("/api/telemetry", methods=["POST"])
def telemetry_ingest():
    uid = _current_user_id()
    data = request.get_json(force=True, silent=True) or {}
    res = platform_service.record_telemetry(
        user_id=uid,
        event_type=data.get("event_type", "interaction"),
        payload=data.get("payload", {}),
    )
    return jsonify(res)


@app.route("/api/billing/plans")
def billing_plans():
    return jsonify({
        "status": "success",
        "tiers": PRICING_TIERS,
        "topup_packs": CREDIT_TOPUP_PACKS,
        "terms_version": TERMS_VERSION,
        "terms_summary": TERMS_SUMMARY,
    })


@app.route("/api/billing/upgrade", methods=["POST"])
def billing_upgrade():
    uid = _current_user_id()
    data = request.get_json(force=True, silent=True) or {}
    res = platform_service.upgrade_tier(uid, data.get("tier_id", ""))
    return jsonify(res), (200 if res.get("status") == "success" else 400)


@app.route("/api/billing/topup", methods=["POST"])
def billing_topup():
    uid = _current_user_id()
    data = request.get_json(force=True, silent=True) or {}
    res = platform_service.topup_credits(uid, data.get("pack_id", ""))
    return jsonify(res), (200 if res.get("status") == "success" else 400)


@app.route("/api/billing/paystack/initialize", methods=["POST"])
def paystack_initialize():
    uid = _current_user_id()
    data = request.get_json(force=True, silent=True) or {}
    email = data.get("email") or session.get("email") or "customer@trada.io"
    callback_url = f"{request.host_url.rstrip('/')}/?payment=success"
    if data.get("tier_id"):
        res = paystack_service.initialize_subscription(email, uid, data["tier_id"], callback_url)
    elif data.get("pack_id"):
        res = paystack_service.initialize_topup(email, uid, data["pack_id"], callback_url)
    else:
        return jsonify({"status": "error", "message": "Provide tier_id or pack_id"}), 400
    return jsonify(res), (200 if res.get("status") == "success" else 400)


@app.route("/api/billing/paystack/webhook", methods=["POST"])
def paystack_webhook():
    sig = request.headers.get("X-Paystack-Signature", "")
    raw = request.get_data()
    if not paystack_service.verify_webhook_signature(raw, sig):
        return jsonify({"status": "error", "message": "Invalid Paystack signature"}), 401
    event = request.get_json(silent=True) or {}
    if event.get("event") == "charge.success":
        meta = (event.get("data") or {}).get("metadata") or {}
        uid = meta.get("user_id")
        if uid and meta.get("item_type") == "subscription" and meta.get("tier_id"):
            platform_service.upgrade_tier(uid, meta["tier_id"])
        elif uid and meta.get("item_type") == "credit_topup" and meta.get("pack_id"):
            platform_service.topup_credits(uid, meta["pack_id"])
    return jsonify({"status": "ok"}), 200


@app.route("/api/docs")
def api_docs():
    docs_path = os.path.join(BASE_DIR, "DOCS.md")
    content = ""
    if os.path.exists(docs_path):
        with open(docs_path, "r", encoding="utf-8") as f:
            content = f.read()
    return jsonify({
        "status": "success",
        "brand": "trAIda.io",
        "markdown": content,
        "engines": ENGINE_REGISTRY,
    })


@app.route("/api/health")
def health():
    return jsonify({
        "status": "healthy",
        "brand": "trAIda.io",
        "demo_mode": True,
        "database": os.path.exists(DB_PATH),
    })

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
