import os
import json
import math
from typing import Dict, Any, Tuple, List, Optional
from datetime import datetime
import db
from engines import ENGINE_REGISTRY
from engines.technical_ensemble import evaluate_classic_technical, evaluate_wilder_smc
from engines.lexicon_decay import evaluate_lexicon_decay
from engines.hybrid_news_vector import HybridNewsVectorEngine
from engines.edgar_catalysts import evaluate_edgar_catalysts
from storage.s3_vector_store import S3VectorStore

CONFIG_FILE = os.path.abspath(os.path.join(os.path.dirname(__file__), "config.json"))

class TechnicalIndicators:
    """Pure-Python technical analysis indicator calculations."""

    @staticmethod
    def calculate_sma(prices: List[float], period: int) -> float:
        if len(prices) < period or period <= 0:
            return prices[-1] if prices else 0.0
        return sum(prices[-period:]) / period

    @staticmethod
    def calculate_ema_series(prices: List[float], period: int) -> List[float]:
        if not prices:
            return []
        if len(prices) < period:
            multiplier = 2.0 / (period + 1.0)
            ema_series = [prices[0]]
            for price in prices[1:]:
                new_ema = (price - ema_series[-1]) * multiplier + ema_series[-1]
                ema_series.append(new_ema)
            return ema_series
        
        multiplier = 2.0 / (period + 1.0)
        # Seed with initial SMA
        initial_sma = sum(prices[:period]) / period
        ema_series = [initial_sma]
        
        for price in prices[period:]:
            new_ema = (price - ema_series[-1]) * multiplier + ema_series[-1]
            ema_series.append(new_ema)
            
        return ema_series

    @staticmethod
    def calculate_rsi(prices: List[float], period: int = 14) -> float:
        """Standard Wilder's RSI calculation."""
        if len(prices) <= period:
            return 50.0
        
        deltas = [prices[i] - prices[i - 1] for i in range(1, len(prices))]
        gains = [max(d, 0.0) for d in deltas]
        losses = [max(-d, 0.0) for d in deltas]
        
        # Initial averages
        avg_gain = sum(gains[:period]) / period
        avg_loss = sum(losses[:period]) / period
        
        # Smoothed averages
        for i in range(period, len(deltas)):
            avg_gain = (avg_gain * (period - 1) + gains[i]) / period
            avg_loss = (avg_loss * (period - 1) + losses[i]) / period
            
        if avg_loss == 0.0:
            return 100.0 if avg_gain > 0 else 50.0
        
        rs = avg_gain / avg_loss
        rsi = 100.0 - (100.0 / (1.0 + rs))
        return round(rsi, 2)

    @staticmethod
    def calculate_momentum(prices: List[float], period: int = 10) -> float:
        if len(prices) <= period:
            return 0.0
        baseline = prices[-period - 1]
        if baseline == 0.0:
            return 0.0
        pct_change = (prices[-1] - baseline) / baseline
        # Scale to [-1.0, 1.0] using tanh to prevent extreme outliers
        return math.tanh(pct_change * 500.0)


class AIDecisionEngine:
    def __init__(self, config_path: str = CONFIG_FILE, db_path: Optional[str] = None):
        self.config_path = config_path
        self.db_path = db_path
        self.config = self._load_config()
        self.weights = self.config.get("trading_weights", {
            "short_term": 0.5,
            "medium_term": 0.3,
            "long_term": 0.2
        })
        self.indicators = TechnicalIndicators()
        cloud_cfg = self.config.get("cloud_storage", {})
        self.vector_store = S3VectorStore(
            region=cloud_cfg.get("region", "af-south-1"),
            data_bucket=cloud_cfg.get("data_bucket", "taider-stock-data-965010002324-af-south-1"),
            vector_bucket=cloud_cfg.get("vector_bucket", "taider-stock-vectors-965010002324-af-south-1"),
            vector_index=cloud_cfg.get("vector_index", "news-embeddings"),
        )
        self.news_engine = HybridNewsVectorEngine(store=self.vector_store)
        # Seed realistic baseline price buffer for EUR/USD (1.0850 base)
        self.price_buffer: List[float] = [
            1.0845, 1.0847, 1.0846, 1.0848, 1.0850,
            1.0852, 1.0851, 1.0854, 1.0856, 1.0855,
            1.0858, 1.0860, 1.0859, 1.0862, 1.0865,
            1.0864, 1.0867, 1.0870, 1.0868, 1.0872
        ]
        self._init_db()

    def _load_config(self) -> Dict[str, Any]:
        if os.path.exists(self.config_path):
            with open(self.config_path, "r") as f:
                return json.load(f)
        return {
            "trading_weights": {"short_term": 0.5, "medium_term": 0.3, "long_term": 0.2},
            "trade_amount": 100,
            "asset": "EUR/USD"
        }

    def _init_db(self):
        db.init_db(self.db_path)

    def reload_config(self):
        self.config = self._load_config()
        self.weights = self.config.get("trading_weights", self.weights)

    @staticmethod
    def _is_valid_price(p: Any) -> bool:
        """Strict validation for positive, finite floating-point price ticks."""
        if isinstance(p, bool):
            return False
        if isinstance(p, (int, float)):
            return math.isfinite(p) and p > 0.0
        try:
            val = float(p)
            return math.isfinite(val) and val > 0.0
        except (TypeError, ValueError):
            return False

    def _neutral_signals(self, last_price: float = 0.0) -> Dict[str, Any]:
        """Provides unified schema for neutral fallback signal dictionary."""
        lp = float(last_price) if self._is_valid_price(last_price) else 0.0
        return {
            "short_term_signal": 0.0,
            "medium_term_signal": 0.0,
            "long_term_signal": 0.0,
            "rsi": 50.0,
            "ema_fast": lp,
            "ema_slow": lp,
            "ema_short": lp,
            "ema_medium": lp,
            "momentum": 0.0,
            "last_price": lp
        }

    def add_price_tick(self, price: Any) -> bool:
        if self._is_valid_price(price):
            self.price_buffer.append(float(price))
            if len(self.price_buffer) > 200:
                self.price_buffer.pop(0)
            return True
        return False

    def calculate_signals(self, prices: Optional[List[float]] = None) -> Dict[str, Any]:
        if prices is not None:
            if not isinstance(prices, (list, tuple)) or len(prices) < 5:
                lp = prices[-1] if (prices and self._is_valid_price(prices[-1])) else 0.0
                return self._neutral_signals(lp)
            if any(not self._is_valid_price(p) for p in prices):
                valid_ticks = [float(p) for p in prices if self._is_valid_price(p)]
                lp = valid_ticks[-1] if valid_ticks else 0.0
                return self._neutral_signals(lp)
            series = [float(p) for p in prices]
        else:
            series = [float(p) for p in self.price_buffer if self._is_valid_price(p)]
            if len(series) < 5:
                lp = series[-1] if series else 0.0
                return self._neutral_signals(lp)

        # 1. Short-Term Signal: Fast EMA Crossover (EMA 3 vs EMA 7) + Short Momentum
        ema_3_series = self.indicators.calculate_ema_series(series, 3)
        ema_7_series = self.indicators.calculate_ema_series(series, 7)
        ema_3 = ema_3_series[-1]
        ema_7 = ema_7_series[-1]
        
        denom_short = ema_7 if (ema_7 != 0.0 and math.isfinite(ema_7)) else 1.0
        diff_short = (ema_3 - ema_7) / denom_short
        if math.isnan(diff_short) or math.isinf(diff_short):
            short_term_signal = 0.0
        else:
            short_term_signal = max(-1.0, min(1.0, math.tanh(diff_short * 1500.0)))

        # 2. Medium-Term Signal: 14-period RSI Oscillator
        rsi_val = self.indicators.calculate_rsi(series, min(14, len(series) - 1))
        # RSI < 40 oversold (bullish reversal -> +), RSI > 60 overbought (bearish reversal -> -)
        # Center at 50, invert so low RSI = positive buy signal, high RSI = negative sell signal
        # Alternatively, in momentum/trend: RSI > 50 is bullish trend.
        # ExpertOption binary options: trend continuation or mean reversion.
        # We blend momentum & RSI: (RSI - 50) / 25 gives trend confirmation.
        if math.isnan(rsi_val) or math.isinf(rsi_val):
            rsi_val = 50.0
            medium_term_signal = 0.0
        else:
            rsi_signal = max(-1.0, min(1.0, (rsi_val - 50.0) / 25.0))
            medium_term_signal = rsi_signal

        # 3. Long-Term Signal: Trend Alignment (Price vs EMA 15 / SMA 20) + Multi-period momentum
        ema_15_series = self.indicators.calculate_ema_series(series, min(15, len(series)))
        ema_15 = ema_15_series[-1]
        denom_long = ema_15 if (ema_15 != 0.0 and math.isfinite(ema_15)) else 1.0
        diff_long = (series[-1] - ema_15) / denom_long
        mom = self.indicators.calculate_momentum(series, min(8, len(series) - 1))
        if math.isnan(diff_long) or math.isinf(diff_long) or math.isnan(mom) or math.isinf(mom):
            long_term_signal = 0.0
        else:
            long_term_signal = max(-1.0, min(1.0, math.tanh(diff_long * 1000.0) * 0.7 + mom * 0.3))

        return {
            "short_term_signal": round(short_term_signal, 4),
            "medium_term_signal": round(medium_term_signal, 4),
            "long_term_signal": round(long_term_signal, 4),
            "rsi": rsi_val,
            "ema_fast": round(ema_3, 5),
            "ema_slow": round(ema_7, 5),
            "ema_short": round(ema_3, 5),
            "ema_medium": round(ema_7, 5),
            "momentum": round(mom, 4),
            "last_price": series[-1]
        }

    def get_market_statistics(self, prices: Optional[List[float]] = None) -> Dict[str, float]:
        stats = self.calculate_signals(prices)
        return {
            "short_term_signal": stats["short_term_signal"],
            "medium_term_signal": stats["medium_term_signal"],
            "long_term_signal": stats["long_term_signal"]
        }

    def get_decision(self, market_data: Optional[List[float]] = None, weights: Optional[Dict[str, float]] = None) -> Tuple[str, Dict[str, Any]]:
        signal_data = self.calculate_signals(market_data)
        active_weights = weights if weights is not None else self.weights

        w_short = float(active_weights.get("short_term", 0.5))
        w_medium = float(active_weights.get("medium_term", 0.3))
        w_long = float(active_weights.get("long_term", 0.2))

        weighted_score = (
            signal_data["short_term_signal"] * w_short +
            signal_data["medium_term_signal"] * w_medium +
            signal_data["long_term_signal"] * w_long
        )
        total_weight = w_short + w_medium + w_long
        composite_score = weighted_score / total_weight if total_weight > 0 else 0.0
        if math.isnan(composite_score) or math.isinf(composite_score):
            composite_score = 0.0
        composite_score = round(composite_score, 4)

        if composite_score > 0.2:
            decision = "buy"
        elif composite_score < -0.2:
            decision = "sell"
        else:
            decision = "hold"

        details = {
            "decision": decision,
            "composite_score": composite_score,
            "weights": {
                "short_term": w_short,
                "medium_term": w_medium,
                "long_term": w_long
            },
            "signals": signal_data,
            "threshold": 0.2
        }

        return decision, details

    def make_decision(self) -> Tuple[str, Dict[str, float]]:
        """Legacy compatibility wrapper."""
        decision, details = self.get_decision()
        stats = {
            "short_term_signal": details["signals"]["short_term_signal"],
            "medium_term_signal": details["signals"]["medium_term_signal"],
            "long_term_signal": details["signals"]["long_term_signal"]
        }
        return decision, stats

    def log_trade(
        self,
        decision: str,
        amount: float,
        status: str = "executed",
        profit_loss: float = 0.0,
        asset: str = "EUR/USD",
        details: Optional[Dict[str, Any]] = None
    ) -> int:
        short_w = self.weights.get("short_term", 0.5)
        med_w = self.weights.get("medium_term", 0.3)
        long_w = self.weights.get("long_term", 0.2)
        comp_score = details.get("composite_score") if details else None

        return db.log_trade(
            decision=decision,
            amount=amount,
            status=status,
            profit_loss=profit_loss,
            asset=asset,
            account_type="demo",
            short_term_weight=short_w,
            medium_term_weight=med_w,
            long_term_weight=long_w,
            composite_score=comp_score,
            signal_details=details,
            db_path=self.db_path
        )

    def get_router_config(self) -> Dict[str, Any]:
        return self.config.get("ai_router", {
            "enabled": False,
            "proxy_url": "http://127.0.0.1:20128/v1",
            "router_path": "/home/m/tAIder/9router-master/9router-master",
            "model": "gpt-4o-mini"
        })

    def get_hybrid_decision(
        self,
        asset: Optional[str] = None,
        market_data: Optional[List[float]] = None,
        headlines: Optional[List[Dict[str, Any]]] = None,
        recent_filings: Optional[List[Dict[str, Any]]] = None,
        live_fetch: bool = False,
    ) -> Tuple[str, Dict[str, Any]]:
        """Fuse ONLY user-checked modular engines with auto-normalized priority weights."""
        sym = (asset or self.config.get("asset", "AAPL")).upper()
        series = (
            [float(p) for p in market_data if self._is_valid_price(p)]
            if market_data is not None
            else [float(p) for p in self.price_buffer if self._is_valid_price(p)]
        )
        enabled_map = self.config.get(
            "enabled_engines",
            {k: v["default_enabled"] for k, v in ENGINE_REGISTRY.items()},
        )
        weight_map = self.config.get(
            "engine_weights",
            {k: v["default_weight"] for k, v in ENGINE_REGISTRY.items()},
        )
        hp = self.config.get("hybrid_pipeline", {})
        news_h = int(hp.get("news_update_hours", 3))
        stock_h = int(hp.get("stock_update_hours", 3))
        lag_h = float(hp.get("hybrid_lag_hours", 1.5))
        daily_w = float(hp.get("daily_sentiment_weight", 0.35))

        engine_results: Dict[str, Dict[str, Any]] = {
            "classic_technical": evaluate_classic_technical(series),
            "wilder_smc": evaluate_wilder_smc(series),
            "stocksight_lexicon": evaluate_lexicon_decay(
                headlines=headlines, half_life_min=max(15.0, lag_h * 60.0)
            ),
            "hybrid_news_vector": self.news_engine.evaluate(
                ticker=sym,
                headlines=headlines,
                news_window_hours=news_h,
                stock_update_hours=stock_h,
                hybrid_lag_hours=lag_h,
                daily_baseline_weight=daily_w,
                live_fetch=live_fetch,
            ),
            "edgar_catalysts": evaluate_edgar_catalysts(
                ticker=sym, live_fetch=live_fetch, recent_filings=recent_filings
            ),
        }

        weighted_sum = 0.0
        total_w = 0.0
        active_engines: List[str] = []
        legend: List[Dict[str, Any]] = []

        for eng_id, meta in ENGINE_REGISTRY.items():
            is_on = bool(enabled_map.get(eng_id, meta["default_enabled"]))
            raw_w = max(0.0, float(weight_map.get(eng_id, meta["default_weight"])))
            res = engine_results[eng_id]
            res["enabled"] = is_on
            res["weight"] = raw_w
            res["label"] = meta["label"]
            res["short_label"] = meta["short_label"]
            res["color"] = meta["color"]
            if is_on and raw_w > 0.0:
                weighted_sum += float(res.get("score", 0.0)) * raw_w
                total_w += raw_w
                active_engines.append(eng_id)
            legend.append({
                "id": eng_id,
                "label": meta["label"],
                "short_label": meta["short_label"],
                "color": meta["color"],
                "enabled": is_on,
                "weight": raw_w,
                "score": float(res.get("score", 0.0)),
            })

        hybrid_score = round(weighted_sum / total_w, 4) if total_w > 0.0 else 0.0
        if math.isnan(hybrid_score) or math.isinf(hybrid_score):
            hybrid_score = 0.0

        if hybrid_score > 0.2:
            decision = "buy"
            impact = "adding_value"
        elif hybrid_score < -0.2:
            decision = "sell"
            impact = "taking_away"
        else:
            decision = "hold"
            impact = "adding_value" if hybrid_score > 0.05 else ("taking_away" if hybrid_score < -0.05 else "neutral")

        return decision, {
            "asset": sym,
            "decision": decision,
            "hybrid_score": hybrid_score,
            "value_impact": impact,
            "active_engines": active_engines,
            "engines": engine_results,
            "legend": legend,
            "hybrid_pipeline": {
                "news_update_hours": news_h,
                "stock_update_hours": stock_h,
                "hybrid_lag_hours": lag_h,
                "daily_sentiment_weight": daily_w,
            },
            "timestamp": datetime.utcnow().isoformat() + "Z",
        }

    def query_router_sentiment(self, asset: str = "EUR/USD") -> Optional[float]:
        """Optional hook to query 9router proxy for LLM macro sentiment analysis."""
        router_cfg = self.get_router_config()
        if not router_cfg.get("enabled", False):
            return None
        # When enabled, routes request to local 9router proxy to benefit from RTK compression
        # e.g. POST to router_cfg['proxy_url'] + '/chat/completions'
        return 0.0



if __name__ == "__main__":
    engine = AIDecisionEngine()
    decision, details = engine.get_decision()
    print(f"Decision: {decision}")
    print(f"Details: {json.dumps(details, indent=2)}")
