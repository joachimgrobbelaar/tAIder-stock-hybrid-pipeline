"""Hybrid News Vector Engine (#10B981): 3h/adaptive fetch, S3 Vectors dedup, FLS & Narrative Shift."""

import math
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from engines.lexicon_decay import score_text_lexicon
from storage.s3_vector_store import S3VectorStore, embed_text_256

REPRINT_SIMILARITY_THRESHOLD = 0.92


def fetch_google_news_rss(ticker: str, window_hours: int = 3, limit: int = 10) -> List[Dict[str, Any]]:
    """Fetch recent Google News RSS headlines for a ticker within window_hours."""
    q = urllib.parse.quote(f"{ticker} stock when:{max(1, int(window_hours))}h")
    url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
    req = urllib.request.Request(url, headers={"User-Agent": "tAIderStockHybrid/1.0"})
    items: List[Dict[str, Any]] = []
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            xml_bytes = resp.read()
        root = ET.fromstring(xml_bytes)
        for item in root.findall(".//item")[:limit]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            if title:
                items.append({
                    "ticker": ticker.upper(),
                    "title": title,
                    "url": link,
                    "published": pub,
                    "source": "google_news_rss",
                    "age_min": window_hours * 30.0,
                })
    except Exception:
        pass
    return items


class HybridNewsVectorEngine:
    """Fetches news, deduplicates reprints via S3 Vectors, and computes Narrative Shift (ΔS)."""

    def __init__(self, store: Optional[S3VectorStore] = None):
        self.store = store or S3VectorStore()

    def evaluate(
        self,
        ticker: str,
        headlines: Optional[List[Dict[str, Any]]] = None,
        news_window_hours: int = 3,
        stock_update_hours: int = 3,
        hybrid_lag_hours: float = 1.5,
        daily_baseline_weight: float = 0.35,
        live_fetch: bool = False,
    ) -> Dict[str, Any]:
        """Score whether open news reports add or take away value over stock_update_hours."""
        sym = ticker.upper()
        articles = list(headlines) if headlines is not None else []
        if not articles and live_fetch:
            articles = fetch_google_news_rss(sym, window_hours=news_window_hours)

        # Pull cached Lambda/S3 snapshot if no fresh local headlines were supplied
        if not articles:
            snap = self.store.get_snapshot("snapshots/latest_news_signals.json") or {}
            t_snap = (snap.get("tickers") or {}).get(sym)
            if t_snap and t_snap.get("top_headlines"):
                articles = [
                    {"ticker": sym, "title": h, "url": "", "age_min": news_window_hours * 20.0}
                    for h in t_snap["top_headlines"]
                ]

        if not articles:
            return {
                "score": 0.0,
                "narrative_shift": 0.0,
                "baseline_sentiment": 0.0,
                "impact": "neutral",
                "unique_articles": 0,
                "deduped_reprints": 0,
                "stock_update_hours": stock_update_hours,
                "hybrid_lag_hours": hybrid_lag_hours,
                "top_headlines": [],
                "color": "#10B981",
            }

        # Query S3 Vectors for 7-day rolling baseline + reprint detection
        baseline_scores: List[float] = []
        unique_items: List[Dict[str, Any]] = []
        deduped = 0
        now_iso = datetime.now(timezone.utc).isoformat()

        for art in articles:
            title = art.get("title", "").strip()
            if not title:
                continue
            neighbors = self.store.query_similar_news(title, ticker=sym, top_k=5)
            is_reprint = any(n["similarity"] >= REPRINT_SIMILARITY_THRESHOLD for n in neighbors)
            for n in neighbors:
                s_val = n.get("metadata", {}).get("sentiment")
                if isinstance(s_val, (int, float)):
                    baseline_scores.append(float(s_val))
            if is_reprint:
                deduped += 1
                continue

            scored = score_text_lexicon(title)
            weighted_sent = max(-1.0, min(1.0, scored["polarity"] * scored["fls_weight"]))
            unique_items.append({
                "ticker": sym,
                "title": title,
                "url": art.get("url", ""),
                "sentiment": round(weighted_sent, 4),
                "fls_weight": scored["fls_weight"],
                "ingested_at": now_iso,
                "embedding": embed_text_256(f"{sym} {title}"),
            })

        if unique_items:
            self.store.put_news_vectors(unique_items)

        window_sent = (
            sum(i["sentiment"] for i in unique_items) / len(unique_items)
            if unique_items
            else 0.0
        )
        baseline_sent = (
            sum(baseline_scores) / len(baseline_scores) if baseline_scores else 0.0
        )
        narrative_shift = window_sent - baseline_sent

        # Lag attenuation: longer hybrid_lag_hours relative to stock_update_hours dampens short bursts
        horizon_ratio = max(0.25, min(2.0, float(stock_update_hours) / max(0.5, float(hybrid_lag_hours))))
        lag_factor = 1.0 - math.exp(-horizon_ratio)
        blended = (
            (1.0 - daily_baseline_weight) * (0.65 * window_sent + 0.35 * narrative_shift) * lag_factor
            + daily_baseline_weight * baseline_sent
        )
        score = round(max(-1.0, min(1.0, blended)), 4)
        impact = "adding_value" if score > 0.08 else ("taking_away" if score < -0.08 else "neutral")

        return {
            "score": score,
            "window_sentiment": round(window_sent, 4),
            "baseline_sentiment": round(baseline_sent, 4),
            "narrative_shift": round(narrative_shift, 4),
            "impact": impact,
            "unique_articles": len(unique_items),
            "deduped_reprints": deduped,
            "stock_update_hours": stock_update_hours,
            "hybrid_lag_hours": hybrid_lag_hours,
            "top_headlines": [i["title"] for i in unique_items[:3]],
            "color": "#10B981",
        }
