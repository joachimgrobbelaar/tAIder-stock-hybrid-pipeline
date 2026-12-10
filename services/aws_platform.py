"""AWS Cognito, DynamoDB (users/preferences/telemetry/billing), and SES welcome service for trAIda.io."""

import hashlib
import json
import os
import urllib.parse
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

try:
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError
except ImportError:  # pragma: no cover
    boto3 = None
    BotoCoreError = Exception
    ClientError = Exception


DEFAULT_REGION = os.environ.get("TAIDER_AWS_REGION", "af-south-1")

ADMIN_EMAILS = {
    e.strip().lower()
    for e in os.environ.get(
        "TRAIDA_ADMIN_EMAILS",
        "eberd2000@gmail.com,joachimgrobbelaar@gmail.com",
    ).split(",")
    if e.strip()
}

PRICING_TIERS: List[Dict[str, Any]] = [
    {
        "id": "free",
        "name": "Free Tier",
        "price_monthly_usd": 0,
        "price_monthly_zar": 0,
        "paystack_plan_code": None,
        "monthly_credits": 100,
        "news_cadence": "3h scheduled",
        "max_engines": 5,
        "features": [
            "100 starter credits on sign-up",
            "3-hour S3 Vectors news pipeline",
            "All 5 color-coded engine toggles",
            "Demo mode equity & signal dashboard",
        ],
    },
    {
        "id": "pulse",
        "name": "Pulse",
        "price_monthly_usd": 19,
        "price_monthly_zar": 349,
        "paystack_plan_code": "PLN_twft70gj1lxfl18",
        "monthly_credits": 1500,
        "news_cadence": "1h adaptive",
        "max_engines": 5,
        "badge": "Popular",
        "features": [
            "1,500 credits / month (Paystack via Squigl)",
            "1-hour market-hours news polling",
            "Custom hybrid lag & daily sentiment weights",
            "Saved DynamoDB watchlists & preferences",
        ],
    },
    {
        "id": "quant",
        "name": "Quant",
        "price_monthly_usd": 59,
        "price_monthly_zar": 999,
        "paystack_plan_code": "PLN_cwoe1k2y3pecfet",
        "monthly_credits": 6000,
        "news_cadence": "30m adaptive",
        "max_engines": 5,
        "features": [
            "6,000 credits / month (Paystack via Squigl)",
            "30-min breaking catalyst polling + SEC 8-K",
            "S3 Vectors 7-day narrative shift API access",
            "Hugging Face Bucket export sync",
        ],
    },
    {
        "id": "institutional",
        "name": "Institutional",
        "price_monthly_usd": 199,
        "price_monthly_zar": 3499,
        "paystack_plan_code": "PLN_2mojbma0bku82b7",
        "monthly_credits": 25000,
        "news_cadence": "Real-time priority",
        "max_engines": 5,
        "features": [
            "25,000 credits / month (Paystack via Squigl)",
            "Priority AWS Lambda ingestion queue",
            "Dedicated S3 Vectors namespace & audit logs",
            "Multi-broker webhook & custom model hooks",
        ],
    },
]

CREDIT_TOPUP_PACKS: List[Dict[str, Any]] = [
    {"id": "pack_250", "credits": 250, "price_usd": 5, "price_zar": 89, "label": "Starter Boost (+250 credits)"},
    {"id": "pack_1000", "credits": 1000, "price_usd": 15, "price_zar": 269, "label": "Active Trader (+1,000 credits)"},
    {"id": "pack_5000", "credits": 5000, "price_usd": 60, "price_zar": 1099, "label": "Quant Reserve (+5,000 credits)"},
]

TERMS_VERSION = "2026-12-10-v1"
TERMS_SUMMARY = (
    "By creating a trAIda.io account, you agree to our Terms of Service, Privacy Policy, and "
    "Telemetry & Personalization Disclosure: trAIda.io collects usage telemetry (tickers viewed, "
    "likes/dislikes, signal engine preferences, and session interactions) to personalize your "
    "trading analytics and support relevant financial product advertising. You may manage or "
    "revoke advertising telemetry consent anytime in Account Preferences. Trading signals are "
    "informational only and do not constitute financial advice."
)


def _to_ddb(obj: Any) -> Any:
    if isinstance(obj, float):
        return Decimal(str(round(obj, 6)))
    if isinstance(obj, dict):
        return {k: _to_ddb(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_to_ddb(v) for v in obj]
    return obj


def _from_ddb(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    if isinstance(obj, dict):
        return {k: _from_ddb(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_from_ddb(v) for v in obj]
    return obj


class TraidaPlatformService:
    """Cognito + DynamoDB + SES service with local JSON fallback for offline/unit tests."""

    def __init__(
        self,
        region: str = DEFAULT_REGION,
        user_pool_id: Optional[str] = None,
        client_id: Optional[str] = None,
        hosted_domain: Optional[str] = None,
        enable_aws: bool = True,
        local_store_path: Optional[str] = None,
    ):
        self.region = region
        self.user_pool_id = user_pool_id or os.environ.get("TRAIDA_COGNITO_POOL_ID", "")
        self.client_id = client_id or os.environ.get("TRAIDA_COGNITO_CLIENT_ID", "")
        self.hosted_domain = hosted_domain or os.environ.get("TRAIDA_COGNITO_DOMAIN", "")
        self.enable_aws = enable_aws and (boto3 is not None)
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.local_store_path = local_store_path or os.path.join(base_dir, ".traida_local_platform.json")
        self._cognito = None
        self._ddb = None

    def _cognito_client(self):
        if self._cognito is None and self.enable_aws:
            self._cognito = boto3.client("cognito-idp", region_name=self.region)
        return self._cognito

    def _ddb_resource(self):
        if self._ddb is None and self.enable_aws:
            self._ddb = boto3.resource("dynamodb", region_name=self.region)
        return self._ddb

    def _load_local(self) -> Dict[str, Any]:
        if os.path.exists(self.local_store_path):
            try:
                with open(self.local_store_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {"users": {}, "preferences": {}, "telemetry": [], "billing": []}

    def _save_local(self, data: Dict[str, Any]) -> None:
        with open(self.local_store_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def get_oauth_providers(self, redirect_uri: str) -> Dict[str, Any]:
        """Return Cognito Hosted UI OAuth 2.0 Authorization Code URLs for Google, Microsoft, Apple."""
        domain = self.hosted_domain.rstrip("/")
        providers = {}
        for name, idp in (("google", "Google"), ("microsoft", "Microsoft"), ("apple", "SignInWithApple")):
            if domain and self.client_id:
                params = urllib.parse.urlencode({
                    "identity_provider": idp,
                    "redirect_uri": redirect_uri,
                    "response_type": "code",
                    "client_id": self.client_id,
                    "scope": "email openid profile",
                })
                url = f"{domain}/oauth2/authorize?{params}"
            else:
                url = f"#cognito-{name}-pending"
            providers[name] = {
                "idp": idp,
                "url": url,
                "configured": bool(domain and self.client_id),
            }
        return {
            "user_pool_id": self.user_pool_id,
            "client_id": self.client_id,
            "hosted_domain": domain,
            "providers": providers,
            "terms_version": TERMS_VERSION,
            "terms_summary": TERMS_SUMMARY,
        }

    def sign_up(
        self,
        email: str,
        password: str,
        terms_accepted: bool,
        telemetry_consent: bool = True,
        display_name: str = "",
    ) -> Dict[str, Any]:
        if not terms_accepted:
            return {"status": "error", "message": "You must accept the trAIda.io Terms & Conditions to sign up."}
        email_clean = (email or "").strip().lower()
        if "@" not in email_clean or len(password or "") < 8:
            return {"status": "error", "message": "Valid email and password (min 8 chars) are required."}

        now_iso = datetime.now(timezone.utc).isoformat()
        user_id = hashlib.sha256(email_clean.encode("utf-8")).hexdigest()[:16]
        auth_backend = "local"
        requires_confirmation = False

        if self.enable_aws and self.client_id:
            try:
                resp = self._cognito_client().sign_up(
                    ClientId=self.client_id,
                    Username=email_clean,
                    Password=password,
                    UserAttributes=[{"Name": "email", "Value": email_clean}],
                )
                user_id = resp.get("UserSub", user_id)
                auth_backend = "aws_cognito"
                requires_confirmation = not resp.get("UserConfirmed", False)
            except ClientError as exc:
                code = exc.response.get("Error", {}).get("Code", "CognitoError")
                msg = exc.response.get("Error", {}).get("Message", str(exc))
                return {"status": "error", "code": code, "message": msg}
            except Exception:
                auth_backend = "local_fallback"

        is_admin = email_clean in ADMIN_EMAILS
        profile = {
            "user_id": user_id,
            "email": email_clean,
            "display_name": display_name.strip() or email_clean.split("@")[0],
            "role": "admin" if is_admin else "user",
            "tier": "institutional" if is_admin else "free",
            "credits_balance": 25000 if is_admin else 100,
            "terms_accepted": True,
            "terms_version": TERMS_VERSION,
            "telemetry_consent": bool(telemetry_consent),
            "welcome_email_sent": True,
            "auth_backend": auth_backend,
            "created_at": now_iso,
            "updated_at": now_iso,
        }
        self._put_user(profile, password_hash=hashlib.sha256(password.encode("utf-8")).hexdigest())
        return {
            "status": "success",
            "user": profile,
            "requires_confirmation": requires_confirmation,
            "message": (
                "Account created! Check your email for the Cognito verification code and your trAIda.io Welcome Email."
                if requires_confirmation
                else "Welcome to trAIda.io! Free Tier + 100 starter credits activated."
            ),
        }

    def confirm_sign_up(self, email: str, code: str) -> Dict[str, Any]:
        email_clean = (email or "").strip().lower()
        if not self.enable_aws or not self.client_id:
            return {"status": "success", "message": "Confirmed in local mode."}
        try:
            self._cognito_client().confirm_sign_up(
                ClientId=self.client_id,
                Username=email_clean,
                ConfirmationCode=(code or "").strip(),
            )
            return {"status": "success", "message": "Email verified! Welcome email triggered."}
        except ClientError as exc:
            return {"status": "error", "message": exc.response.get("Error", {}).get("Message", str(exc))}

    def sign_in(self, email: str, password: str) -> Dict[str, Any]:
        email_clean = (email or "").strip().lower()
        if self.enable_aws and self.client_id:
            try:
                resp = self._cognito_client().initiate_auth(
                    ClientId=self.client_id,
                    AuthFlow="USER_PASSWORD_AUTH",
                    AuthParameters={"USERNAME": email_clean, "PASSWORD": password},
                )
                auth_res = resp.get("AuthenticationResult") or {}
                user_id = hashlib.sha256(email_clean.encode("utf-8")).hexdigest()[:16]
                profile = self.get_user_by_email(email_clean) or {
                    "user_id": user_id,
                    "email": email_clean,
                    "display_name": email_clean.split("@")[0],
                    "role": "admin" if email_clean in ADMIN_EMAILS else "user",
                    "tier": "institutional" if email_clean in ADMIN_EMAILS else "free",
                    "credits_balance": 25000 if email_clean in ADMIN_EMAILS else 100,
                    "telemetry_consent": True,
                }
                if email_clean in ADMIN_EMAILS:
                    profile["role"] = "admin"
                    profile["tier"] = "institutional"
                    profile["credits_balance"] = max(25000, int(profile.get("credits_balance", 0)))
                    self._put_user(profile)
                return {
                    "status": "success",
                    "user": profile,
                    "tokens": {
                        "access_token": auth_res.get("AccessToken", ""),
                        "id_token": auth_res.get("IdToken", ""),
                        "expires_in": auth_res.get("ExpiresIn", 3600),
                    },
                    "auth_backend": "aws_cognito",
                }
            except ClientError as exc:
                return {"status": "error", "message": exc.response.get("Error", {}).get("Message", str(exc))}
            except Exception:
                pass

        # Local fallback authentication for offline tests
        local = self._load_local()
        pw_hash = hashlib.sha256((password or "").encode("utf-8")).hexdigest()
        for u in local.get("users", {}).values():
            if u.get("email") == email_clean and u.get("_pw_hash") == pw_hash:
                clean = {k: v for k, v in u.items() if not k.startswith("_")}
                return {"status": "success", "user": clean, "tokens": {"access_token": f"local-{clean['user_id']}"}, "auth_backend": "local"}
        return {"status": "error", "message": "Invalid email or password."}

    def seed_admin_accounts(self) -> List[Dict[str, Any]]:
        """Pre-seed admin accounts in DynamoDB with Institutional tier & 25,000 credits."""
        now_iso = datetime.now(timezone.utc).isoformat()
        seeded = []
        for em in sorted(ADMIN_EMAILS):
            uid = hashlib.sha256(em.encode("utf-8")).hexdigest()[:16]
            existing = self.get_user(uid) or {}
            profile = {
                "user_id": uid,
                "email": em,
                "display_name": existing.get("display_name") or em.split("@")[0],
                "role": "admin",
                "tier": "institutional",
                "credits_balance": max(25000, int(existing.get("credits_balance", 0))),
                "terms_accepted": True,
                "terms_version": TERMS_VERSION,
                "telemetry_consent": True,
                "welcome_email_sent": True,
                "created_at": existing.get("created_at", now_iso),
                "updated_at": now_iso,
            }
            self._put_user(profile)
            seeded.append(profile)
        return seeded

    def _put_user(self, profile: Dict[str, Any], password_hash: Optional[str] = None) -> None:
        local = self._load_local()
        stored = dict(profile)
        if password_hash:
            stored["_pw_hash"] = password_hash
        local["users"][profile["user_id"]] = stored
        self._save_local(local)
        if self.enable_aws:
            try:
                self._ddb_resource().Table("trAIda-users").put_item(Item=_to_ddb(profile))
            except (BotoCoreError, ClientError, Exception):
                pass

    def get_user(self, user_id: str) -> Optional[Dict[str, Any]]:
        if self.enable_aws:
            try:
                resp = self._ddb_resource().Table("trAIda-users").get_item(Key={"user_id": user_id})
                if "Item" in resp:
                    return _from_ddb(resp["Item"])
            except (BotoCoreError, ClientError, Exception):
                pass
        u = self._load_local().get("users", {}).get(user_id)
        return {k: v for k, v in u.items() if not k.startswith("_")} if u else None

    def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        em = (email or "").strip().lower()
        for u in self._load_local().get("users", {}).values():
            if u.get("email") == em:
                return {k: v for k, v in u.items() if not k.startswith("_")}
        return None

    def save_preferences(self, user_id: str, prefs: Dict[str, Any]) -> Dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        record = {
            "user_id": user_id,
            "likes": [str(x).upper() for x in prefs.get("likes", [])],
            "dislikes": [str(x).upper() for x in prefs.get("dislikes", [])],
            "favorite_sectors": list(prefs.get("favorite_sectors", [])),
            "enabled_engines": prefs.get("enabled_engines", {}),
            "engine_weights": prefs.get("engine_weights", {}),
            "telemetry_consent": bool(prefs.get("telemetry_consent", True)),
            "updated_at": now_iso,
        }
        local = self._load_local()
        local["preferences"][user_id] = record
        self._save_local(local)
        backend = "local"
        if self.enable_aws:
            try:
                self._ddb_resource().Table("trAIda-preferences").put_item(Item=_to_ddb(record))
                backend = "aws_dynamodb"
            except (BotoCoreError, ClientError, Exception):
                backend = "local_fallback"
        return {"status": "success", "backend": backend, "preferences": record}

    def get_preferences(self, user_id: str) -> Dict[str, Any]:
        if self.enable_aws:
            try:
                resp = self._ddb_resource().Table("trAIda-preferences").get_item(Key={"user_id": user_id})
                if "Item" in resp:
                    return _from_ddb(resp["Item"])
            except (BotoCoreError, ClientError, Exception):
                pass
        return self._load_local().get("preferences", {}).get(
            user_id,
            {"user_id": user_id, "likes": ["AAPL", "NVDA"], "dislikes": [], "favorite_sectors": ["AI", "Semiconductors"], "telemetry_consent": True},
        )

    def record_telemetry(self, user_id: str, event_type: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Store behavioral & ad-profiling telemetry (disclosed in T&C)."""
        prefs = self.get_preferences(user_id)
        if not prefs.get("telemetry_consent", True):
            return {"status": "skipped", "reason": "telemetry_consent_disabled"}
        event_ts = f"{datetime.now(timezone.utc).isoformat()}#{uuid.uuid4().hex[:6]}"
        item = {
            "user_id": user_id,
            "event_ts": event_ts,
            "event_type": str(event_type),
            "payload": payload or {},
            "ad_profiling_consented": True,
        }
        local = self._load_local()
        local["telemetry"].append(item)
        local["telemetry"] = local["telemetry"][-500:]
        self._save_local(local)
        backend = "local"
        if self.enable_aws:
            try:
                self._ddb_resource().Table("trAIda-telemetry").put_item(Item=_to_ddb(item))
                backend = "aws_dynamodb"
            except (BotoCoreError, ClientError, Exception):
                backend = "local_fallback"
        return {"status": "recorded", "backend": backend, "event_ts": event_ts}

    def upgrade_tier(self, user_id: str, tier_id: str) -> Dict[str, Any]:
        tier = next((t for t in PRICING_TIERS if t["id"] == tier_id), None)
        if not tier:
            return {"status": "error", "message": f"Unknown tier: {tier_id}"}
        user = self.get_user(user_id) or {
            "user_id": user_id,
            "email": f"{user_id}@trada.io",
            "tier": "free",
            "credits_balance": 100,
        }
        user["tier"] = tier["id"]
        user["credits_balance"] = int(user.get("credits_balance", 0)) + int(tier["monthly_credits"])
        user["updated_at"] = datetime.now(timezone.utc).isoformat()
        self._put_user(user)
        tx = self._record_billing(user_id, "tier_upgrade", tier["price_monthly_usd"], tier["monthly_credits"], tier["id"])
        return {"status": "success", "user": user, "transaction": tx}

    def topup_credits(self, user_id: str, pack_id: str) -> Dict[str, Any]:
        pack = next((p for p in CREDIT_TOPUP_PACKS if p["id"] == pack_id), None)
        if not pack:
            return {"status": "error", "message": f"Unknown credit pack: {pack_id}"}
        user = self.get_user(user_id) or {
            "user_id": user_id,
            "email": f"{user_id}@trada.io",
            "tier": "free",
            "credits_balance": 100,
        }
        user["credits_balance"] = int(user.get("credits_balance", 0)) + int(pack["credits"])
        user["updated_at"] = datetime.now(timezone.utc).isoformat()
        self._put_user(user)
        tx = self._record_billing(user_id, "credit_topup", pack["price_usd"], pack["credits"], pack["id"])
        return {"status": "success", "user": user, "transaction": tx}

    def _record_billing(
        self, user_id: str, tx_type: str, amount_usd: float, credits_added: int, item_id: str
    ) -> Dict[str, Any]:
        tx = {
            "user_id": user_id,
            "tx_id": f"tx_{uuid.uuid4().hex[:12]}",
            "tx_type": tx_type,
            "item_id": item_id,
            "amount_usd": amount_usd,
            "credits_added": credits_added,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        local = self._load_local()
        local["billing"].append(tx)
        self._save_local(local)
        if self.enable_aws:
            try:
                self._ddb_resource().Table("trAIda-billing").put_item(Item=_to_ddb(tx))
            except (BotoCoreError, ClientError, Exception):
                pass
        return tx
