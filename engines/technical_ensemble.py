"""Technical ensemble engines: Classic Technical (#38BDF8) + Wilder/SMC (#A855F7)."""

import math
from typing import Any, Dict, List


def _ema_series(prices: List[float], period: int) -> List[float]:
    if not prices:
        return []
    k = 2.0 / (period + 1.0)
    if len(prices) < period:
        out = [prices[0]]
        for p in prices[1:]:
            out.append((p - out[-1]) * k + out[-1])
        return out
    out = [sum(prices[:period]) / period]
    for p in prices[period:]:
        out.append((p - out[-1]) * k + out[-1])
    return out


def _wilder_rsi(prices: List[float], period: int = 14) -> float:
    if len(prices) <= period:
        return 50.0
    deltas = [prices[i] - prices[i - 1] for i in range(1, len(prices))]
    gains = [max(d, 0.0) for d in deltas]
    losses = [max(-d, 0.0) for d in deltas]
    avg_g = sum(gains[:period]) / period
    avg_l = sum(losses[:period]) / period
    for i in range(period, len(deltas)):
        avg_g = (avg_g * (period - 1) + gains[i]) / period
        avg_l = (avg_l * (period - 1) + losses[i]) / period
    if avg_l == 0.0:
        return 100.0 if avg_g > 0 else 50.0
    rs = avg_g / avg_l
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


def evaluate_classic_technical(prices: List[float]) -> Dict[str, Any]:
    """Classic EMA crossover + linear slope regime."""
    if not prices or len(prices) < 5:
        return {"score": 0.0, "regime": "neutral", "slope": 0.0, "color": "#38BDF8"}
    ema_fast = _ema_series(prices, 3)[-1]
    ema_slow = _ema_series(prices, 7)[-1]
    ema_long = _ema_series(prices, min(15, len(prices)))[-1]
    denom = ema_slow if ema_slow != 0 else 1.0
    cross = math.tanh(((ema_fast - ema_slow) / denom) * 1500.0)
    trend = math.tanh(((prices[-1] - ema_long) / (ema_long or 1.0)) * 1000.0)
    slope = (prices[-1] - prices[-5]) / (prices[-5] or 1.0)
    score = round(max(-1.0, min(1.0, 0.5 * cross + 0.35 * trend + 0.15 * math.tanh(slope * 400.0))), 4)
    regime = "uptrend" if score > 0.15 else ("downtrend" if score < -0.15 else "ranging")
    return {
        "score": score,
        "regime": regime,
        "slope": round(slope, 6),
        "ema_fast": round(ema_fast, 5),
        "ema_slow": round(ema_slow, 5),
        "color": "#38BDF8",
    }


def evaluate_wilder_smc(prices: List[float]) -> Dict[str, Any]:
    """Wilder RSI reversal/momentum + Smart Money Concepts Fair Value Gap detection."""
    if not prices or len(prices) < 6:
        return {
            "score": 0.0,
            "rsi": 50.0,
            "fvg_detected": False,
            "order_block": "neutral",
            "color": "#A855F7",
        }
    rsi = _wilder_rsi(prices, min(14, len(prices) - 1))
    rsi_score = max(-1.0, min(1.0, (rsi - 50.0) / 25.0))

    # Detect bullish/bearish Fair Value Gap (3-candle displacement)
    p0, p1, p2 = prices[-3], prices[-2], prices[-1]
    step1 = (p1 - p0) / (p0 or 1.0)
    step2 = (p2 - p1) / (p1 or 1.0)
    fvg_detected = abs(step1) > 0.0012 and (step1 * step2 > 0)
    smc_bias = 0.0
    order_block = "neutral"
    if fvg_detected:
        if step1 > 0:
            smc_bias = 0.45
            order_block = "bullish_demand"
        else:
            smc_bias = -0.45
            order_block = "bearish_supply"

    score = round(max(-1.0, min(1.0, 0.65 * rsi_score + 0.35 * smc_bias)), 4)
    return {
        "score": score,
        "rsi": rsi,
        "fvg_detected": fvg_detected,
        "order_block": order_block,
        "color": "#A855F7",
    }
