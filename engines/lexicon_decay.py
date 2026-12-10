"""Stocksight-inspired fast lexicon sentiment with exponential time decay (#F59E0B)."""

import math
import re
from typing import Any, Dict, List, Optional

BULLISH_LEXICON = {
    "beat": 0.8, "beats": 0.8, "surge": 0.9, "surges": 0.9, "rally": 0.8, "upgrade": 0.85,
    "upgraded": 0.85, "growth": 0.6, "profit": 0.65, "bullish": 0.9, "record": 0.7,
    "strong": 0.6, "gain": 0.6, "gains": 0.6, "outperform": 0.8, "buy": 0.7, "soar": 0.9,
    "soars": 0.9, "approval": 0.75, "partnership": 0.6, "breakthrough": 0.85, "raise": 0.65,
    "raised": 0.65, "dividend": 0.5, "buyback": 0.7,
}
BEARISH_LEXICON = {
    "miss": -0.8, "misses": -0.8, "drop": -0.7, "drops": -0.7, "plunge": -0.95, "plunges": -0.95,
    "downgrade": -0.85, "downgraded": -0.85, "loss": -0.7, "losses": -0.7, "bearish": -0.9,
    "lawsuit": -0.75, "probe": -0.7, "investigation": -0.75, "decline": -0.65, "sell": -0.7,
    "warning": -0.8, "cut": -0.7, "cuts": -0.7, "recall": -0.8, "delay": -0.6,
    "bankruptcy": -1.0, "slump": -0.8, "weak": -0.65, "risk": -0.45, "layoffs": -0.65,
}
FORWARD_LOOKING_CUES = {
    "expect", "expects", "forecast", "guidance", "outlook", "will", "plan", "plans",
    "target", "next", "quarter", "projected", "estimate", "upcoming", "launch", "raises",
}


def score_text_lexicon(text: str) -> Dict[str, float]:
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    if not tokens:
        return {"polarity": 0.0, "fls_weight": 1.0}
    total = 0.0
    hits = 0
    fls_hits = 0
    for tok in tokens:
        if tok in BULLISH_LEXICON:
            total += BULLISH_LEXICON[tok]
            hits += 1
        elif tok in BEARISH_LEXICON:
            total += BEARISH_LEXICON[tok]
            hits += 1
        if tok in FORWARD_LOOKING_CUES:
            fls_hits += 1
    polarity = max(-1.0, min(1.0, total / hits)) if hits else 0.0
    fls_weight = round(1.0 + min(0.5, 0.25 * fls_hits), 2)
    return {"polarity": round(polarity, 4), "fls_weight": fls_weight}


def evaluate_lexicon_decay(
    headlines: Optional[List[Dict[str, Any]]] = None,
    half_life_min: float = 90.0,
) -> Dict[str, Any]:
    """Compute exponentially time-decayed sentiment across recent headlines."""
    if not headlines:
        return {
            "score": 0.0,
            "raw_polarity": 0.0,
            "half_life_min": half_life_min,
            "source_count": 0,
            "label": "neutral",
            "color": "#F59E0B",
        }
    lam = math.log(2.0) / max(1.0, float(half_life_min))
    num = 0.0
    den = 0.0
    raws = []
    for item in headlines:
        title = item.get("title", "")
        age_min = max(0.0, float(item.get("age_min", 30.0)))
        scored = score_text_lexicon(title)
        raws.append(scored["polarity"])
        w = math.exp(-lam * age_min)
        num += scored["polarity"] * w
        den += w
    decayed = round(max(-1.0, min(1.0, num / den)), 4) if den > 0 else 0.0
    raw_avg = round(sum(raws) / len(raws), 4) if raws else 0.0
    label = "positive" if decayed > 0.1 else ("negative" if decayed < -0.1 else "neutral")
    return {
        "score": decayed,
        "raw_polarity": raw_avg,
        "half_life_min": half_life_min,
        "source_count": len(headlines),
        "label": label,
        "color": "#F59E0B",
    }
