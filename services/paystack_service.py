"""Paystack subscription & prepaid top-up checkout integration under Squigl business account."""

import hashlib
import hmac
import json
import os
from typing import Any, Dict, Optional

import requests

try:
    import boto3
except ImportError:  # pragma: no cover
    boto3 = None


PAYSTACK_BASE = "https://api.paystack.co"
PAYSTACK_SECRET_ID = os.environ.get("TRAIDA_PAYSTACK_SECRET_ID", "squigl/prod/paystack_secret_key")
AWS_REGION = os.environ.get("TAIDER_AWS_REGION", "af-south-1")

PAYSTACK_PLANS: Dict[str, Dict[str, Any]] = {
    "pulse": {
        "plan_code": "PLN_twft70gj1lxfl18",
        "name": "trAIda Pulse (Monthly)",
        "amount_cents": 34900,
        "price_zar": 349,
        "currency": "ZAR",
        "credits": 1500,
    },
    "quant": {
        "plan_code": "PLN_cwoe1k2y3pecfet",
        "name": "trAIda Quant (Monthly)",
        "amount_cents": 99900,
        "price_zar": 999,
        "currency": "ZAR",
        "credits": 6000,
    },
    "institutional": {
        "plan_code": "PLN_2mojbma0bku82b7",
        "name": "trAIda Institutional (Monthly)",
        "amount_cents": 349900,
        "price_zar": 3499,
        "currency": "ZAR",
        "credits": 25000,
    },
}

PAYSTACK_TOPUPS: Dict[str, Dict[str, Any]] = {
    "pack_250": {"credits": 250, "amount_cents": 8900, "price_zar": 89, "currency": "ZAR", "label": "Starter Boost (+250 credits)"},
    "pack_1000": {"credits": 1000, "amount_cents": 26900, "price_zar": 269, "currency": "ZAR", "label": "Active Trader (+1,000 credits)"},
    "pack_5000": {"credits": 5000, "amount_cents": 109900, "price_zar": 1099, "currency": "ZAR", "label": "Quant Reserve (+5,000 credits)"},
}


class PaystackSquiglService:
    """Loads Squigl Paystack secret at runtime from AWS Secrets Manager (never hardcoded)."""

    def __init__(self, secret_id: str = PAYSTACK_SECRET_ID, region: str = AWS_REGION):
        self.secret_id = secret_id
        self.region = region
        self._cached_key: Optional[str] = None

    def _get_secret_key(self) -> Optional[str]:
        if self._cached_key:
            return self._cached_key
        env_key = os.environ.get("PAYSTACK_SECRET_KEY")
        if env_key:
            self._cached_key = env_key.strip()
            return self._cached_key
        if boto3 is None:
            return None
        try:
            sm = boto3.client("secretsmanager", region_name=self.region)
            raw = sm.get_secret_value(SecretId=self.secret_id)["SecretString"]
            try:
                parsed = json.loads(raw)
                key = next(iter(parsed.values())) if isinstance(parsed, dict) else str(parsed)
            except Exception:
                key = raw.strip()
            self._cached_key = key.strip()
            return self._cached_key
        except Exception:
            return None

    def initialize_subscription(self, email: str, user_id: str, tier_id: str, callback_url: str) -> Dict[str, Any]:
        plan = PAYSTACK_PLANS.get(tier_id)
        if not plan:
            return {"status": "error", "message": f"No Paystack plan configured for tier: {tier_id}"}
        sk = self._get_secret_key()
        if not sk:
            return {"status": "error", "message": "Paystack secret unavailable in this environment."}
        payload = {
            "email": email,
            "amount": plan["amount_cents"],
            "currency": plan["currency"],
            "plan": plan["plan_code"],
            "callback_url": callback_url,
            "metadata": {
                "business": "Squigl",
                "product": "trAIda.io",
                "user_id": user_id,
                "item_type": "subscription",
                "tier_id": tier_id,
            },
        }
        r = requests.post(
            f"{PAYSTACK_BASE}/transaction/initialize",
            headers={"Authorization": f"Bearer {sk}", "Content-Type": "application/json"},
            json=payload,
            timeout=15,
        ).json()
        if r.get("status"):
            data = r["data"]
            return {
                "status": "success",
                "authorization_url": data["authorization_url"],
                "reference": data["reference"],
                "plan_code": plan["plan_code"],
                "business": "Squigl",
            }
        return {"status": "error", "message": r.get("message", "Paystack initialize failed")}

    def initialize_topup(self, email: str, user_id: str, pack_id: str, callback_url: str) -> Dict[str, Any]:
        pack = PAYSTACK_TOPUPS.get(pack_id)
        if not pack:
            return {"status": "error", "message": f"Unknown top-up pack: {pack_id}"}
        sk = self._get_secret_key()
        if not sk:
            return {"status": "error", "message": "Paystack secret unavailable in this environment."}
        payload = {
            "email": email,
            "amount": pack["amount_cents"],
            "currency": pack["currency"],
            "callback_url": callback_url,
            "metadata": {
                "business": "Squigl",
                "product": "trAIda.io",
                "user_id": user_id,
                "item_type": "credit_topup",
                "pack_id": pack_id,
                "credits": pack["credits"],
            },
        }
        r = requests.post(
            f"{PAYSTACK_BASE}/transaction/initialize",
            headers={"Authorization": f"Bearer {sk}", "Content-Type": "application/json"},
            json=payload,
            timeout=15,
        ).json()
        if r.get("status"):
            data = r["data"]
            return {
                "status": "success",
                "authorization_url": data["authorization_url"],
                "reference": data["reference"],
                "pack_id": pack_id,
                "business": "Squigl",
            }
        return {"status": "error", "message": r.get("message", "Paystack top-up initialize failed")}

    def verify_webhook_signature(self, raw_body: bytes, signature: str) -> bool:
        sk = self._get_secret_key()
        if not sk or not signature:
            return False
        expected = hmac.new(sk.encode("utf-8"), raw_body, hashlib.sha512).hexdigest()
        return hmac.compare_digest(expected, signature.strip())
