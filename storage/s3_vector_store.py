"""AWS S3 + S3 Vectors storage adapter for tAIder Stock Hybrid Pipeline."""

import hashlib
import json
import math
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

try:
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError
except ImportError:  # pragma: no cover
    boto3 = None
    BotoCoreError = Exception
    ClientError = Exception


DEFAULT_REGION = os.environ.get("TAIDER_AWS_REGION", "af-south-1")
DEFAULT_DATA_BUCKET = os.environ.get(
    "TAIDER_S3_DATA_BUCKET", "taider-stock-data-965010002324-af-south-1"
)
DEFAULT_VECTOR_BUCKET = os.environ.get(
    "TAIDER_S3_VECTOR_BUCKET", "taider-stock-vectors-965010002324-af-south-1"
)
DEFAULT_VECTOR_INDEX = os.environ.get("TAIDER_S3_VECTOR_INDEX", "news-embeddings")


def embed_text_256(text: str) -> List[float]:
    """Deterministic 256-dim normalized signed feature-hashing embedding (Lambda-compatible)."""
    vec = [0.0] * 256
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    if not tokens:
        vec[0] = 1.0
        return vec
    for tok in tokens:
        h = hashlib.sha256(tok.encode("utf-8")).digest()
        idx = int.from_bytes(h[:2], "big") % 256
        sign = 1.0 if (h[2] & 1) else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


def cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


class S3VectorStore:
    """Serverless S3 + S3 Vectors persistence with graceful local fallback for tests/offline."""

    def __init__(
        self,
        region: str = DEFAULT_REGION,
        data_bucket: str = DEFAULT_DATA_BUCKET,
        vector_bucket: str = DEFAULT_VECTOR_BUCKET,
        vector_index: str = DEFAULT_VECTOR_INDEX,
        enable_aws: bool = True,
        local_cache_path: Optional[str] = None,
    ):
        self.region = region
        self.data_bucket = data_bucket
        self.vector_bucket = vector_bucket
        self.vector_index = vector_index
        self.enable_aws = enable_aws and (boto3 is not None)
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.local_cache_path = local_cache_path or os.path.join(
            base_dir, ".s3_local_cache.json"
        )
        self._s3 = None
        self._s3v = None

    def _get_s3(self):
        if self._s3 is None and self.enable_aws:
            self._s3 = boto3.client("s3", region_name=self.region)
        return self._s3

    def _get_s3v(self):
        if self._s3v is None and self.enable_aws:
            self._s3v = boto3.client("s3vectors", region_name=self.region)
        return self._s3v

    def _load_local(self) -> Dict[str, Any]:
        if os.path.exists(self.local_cache_path):
            try:
                with open(self.local_cache_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {"vectors": {}, "snapshots": {}}

    def _save_local(self, data: Dict[str, Any]) -> None:
        with open(self.local_cache_path, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def put_news_vectors(self, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Upsert news headline embeddings into S3 Vectors (and local cache)."""
        if not items:
            return {"stored": 0, "backend": "none"}

        payload = []
        local = self._load_local()
        now_iso = datetime.now(timezone.utc).isoformat()
        for item in items:
            ticker = str(item.get("ticker", "UNKNOWN")).upper()
            title = str(item.get("title", "")).strip()
            if not title:
                continue
            emb = item.get("embedding") or embed_text_256(f"{ticker} {title}")
            key = item.get("key") or f"{ticker}-{hashlib.sha1(title.encode()).hexdigest()[:12]}"
            meta = {
                "ticker": ticker,
                "sentiment": float(item.get("sentiment", 0.0)),
                "fls_weight": float(item.get("fls_weight", 1.0)),
                "ingested_at": item.get("ingested_at", now_iso),
                "headline": title[:240],
                "url": str(item.get("url", ""))[:240],
            }
            payload.append({"key": key, "data": {"float32": emb}, "metadata": meta})
            local["vectors"][key] = {"embedding": emb, "metadata": meta}

        self._save_local(local)
        backend = "local"
        if self.enable_aws and payload:
            try:
                self._get_s3v().put_vectors(
                    vectorBucketName=self.vector_bucket,
                    indexName=self.vector_index,
                    vectors=payload,
                )
                backend = "aws_s3vectors"
            except (BotoCoreError, ClientError, Exception):
                backend = "local_fallback"
        return {"stored": len(payload), "backend": backend}

    def query_similar_news(
        self, query_text: str, ticker: Optional[str] = None, top_k: int = 8
    ) -> List[Dict[str, Any]]:
        """Query S3 Vectors for semantic neighbors (used for reprint dedup & 7d baseline)."""
        q_vec = embed_text_256(f"{ticker or ''} {query_text}".strip())
        if self.enable_aws:
            try:
                kwargs: Dict[str, Any] = {
                    "vectorBucketName": self.vector_bucket,
                    "indexName": self.vector_index,
                    "queryVector": {"float32": q_vec},
                    "topK": top_k,
                    "returnMetadata": True,
                    "returnDistance": True,
                }
                if ticker:
                    kwargs["filter"] = {"ticker": {"$eq": ticker.upper()}}
                resp = self._get_s3v().query_vectors(**kwargs)
                results = []
                for v in resp.get("vectors", []):
                    dist = float(v.get("distance", 1.0))
                    results.append({
                        "key": v.get("key"),
                        "similarity": round(max(0.0, 1.0 - dist), 4),
                        "metadata": v.get("metadata", {}),
                    })
                return results
            except (BotoCoreError, ClientError, Exception):
                pass

        # Local fallback semantic search
        local = self._load_local()
        scored = []
        for key, entry in local.get("vectors", {}).items():
            meta = entry.get("metadata", {})
            if ticker and meta.get("ticker") != ticker.upper():
                continue
            sim = cosine_similarity(q_vec, entry.get("embedding", []))
            scored.append({"key": key, "similarity": round(sim, 4), "metadata": meta})
        scored.sort(key=lambda x: x["similarity"], reverse=True)
        return scored[:top_k]

    def put_snapshot(self, key: str, data: Dict[str, Any]) -> Dict[str, Any]:
        """Persist JSON snapshot to S3 General Purpose bucket."""
        local = self._load_local()
        local["snapshots"][key] = data
        self._save_local(local)
        backend = "local"
        if self.enable_aws:
            try:
                self._get_s3().put_object(
                    Bucket=self.data_bucket,
                    Key=key,
                    Body=json.dumps(data, indent=2).encode("utf-8"),
                    ContentType="application/json",
                )
                backend = "aws_s3"
            except (BotoCoreError, ClientError, Exception):
                backend = "local_fallback"
        return {"key": key, "backend": backend}

    def get_snapshot(self, key: str) -> Optional[Dict[str, Any]]:
        """Read latest JSON snapshot from S3 (or local fallback)."""
        if self.enable_aws:
            try:
                obj = self._get_s3().get_object(Bucket=self.data_bucket, Key=key)
                return json.loads(obj["Body"].read().decode("utf-8"))
            except (BotoCoreError, ClientError, Exception):
                pass
        return self._load_local().get("snapshots", {}).get(key)
