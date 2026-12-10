"""Modular signal engine registry and color-coded legend for tAIder Stock Hybrid Pipeline."""

from typing import Dict, Any

ENGINE_REGISTRY: Dict[str, Dict[str, Any]] = {
    "classic_technical": {
        "id": "classic_technical",
        "label": "Classic Technical (EMA & Slope)",
        "short_label": "Classic TA",
        "color": "#38BDF8",
        "description": "EMA(3/7/15) crossover, slope, and short-term momentum",
        "default_enabled": True,
        "default_weight": 0.25,
    },
    "wilder_smc": {
        "id": "wilder_smc",
        "label": "Wilder Reversal & SMC Structure",
        "short_label": "Wilder + SMC",
        "color": "#A855F7",
        "description": "Wilder RSI divergence, Fair Value Gaps (FVG), and Order Block bias",
        "default_enabled": True,
        "default_weight": 0.20,
    },
    "stocksight_lexicon": {
        "id": "stocksight_lexicon",
        "label": "Stocksight Lexicon Decay",
        "short_label": "Lexicon Decay",
        "color": "#F59E0B",
        "description": "Fast financial polarity with exponential half-life time decay",
        "default_enabled": True,
        "default_weight": 0.15,
    },
    "hybrid_news_vector": {
        "id": "hybrid_news_vector",
        "label": "Hybrid News Vector (S3 Vectors ΔS)",
        "short_label": "News Vector ΔS",
        "color": "#10B981",
        "description": "3h/adaptive Google+Yahoo news, cosine reprint dedup (>0.92), FLS weight & Narrative Shift",
        "default_enabled": True,
        "default_weight": 0.25,
    },
    "edgar_catalysts": {
        "id": "edgar_catalysts",
        "label": "SEC EDGAR Catalysts & Insiders",
        "short_label": "SEC EDGAR",
        "color": "#F43F5E",
        "description": "Recent 8-K material events and Form 4 insider transaction bias",
        "default_enabled": True,
        "default_weight": 0.15,
    },
}
