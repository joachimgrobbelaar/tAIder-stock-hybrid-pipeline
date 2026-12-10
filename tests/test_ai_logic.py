import pytest
from ai_logic import TechnicalIndicators, AIDecisionEngine

def test_sma_calculation():
    prices = [10.0, 20.0, 30.0, 40.0, 50.0]
    sma = TechnicalIndicators.calculate_sma(prices, 5)
    assert sma == 30.0
    sma_3 = TechnicalIndicators.calculate_sma(prices, 3)
    assert sma_3 == 40.0

def test_ema_series_calculation():
    prices = [10.0, 11.0, 12.0, 13.0, 14.0, 15.0]
    ema = TechnicalIndicators.calculate_ema_series(prices, 3)
    assert len(ema) == 4
    # The EMA should trend upward with rising prices
    assert ema[-1] > ema[0]

def test_rsi_bounds_and_trends():
    # Strongly upward trend should give high RSI (> 70)
    uptrend = [10.0 + i * 0.5 for i in range(25)]
    rsi_up = TechnicalIndicators.calculate_rsi(uptrend, 14)
    assert 70.0 <= rsi_up <= 100.0

    # Strongly downward trend should give low RSI (< 30)
    downtrend = [25.0 - i * 0.5 for i in range(25)]
    rsi_down = TechnicalIndicators.calculate_rsi(downtrend, 14)
    assert 0.0 <= rsi_down <= 30.0

def test_momentum_direction():
    uptrend = [1.0 + i * 0.01 for i in range(15)]
    mom_up = TechnicalIndicators.calculate_momentum(uptrend, 10)
    assert mom_up > 0

    downtrend = [1.5 - i * 0.01 for i in range(15)]
    mom_down = TechnicalIndicators.calculate_momentum(downtrend, 10)
    assert mom_down < 0

def test_ai_decision_engine_bullish():
    engine = AIDecisionEngine()
    bullish_series = [1.0800 + i * 0.0005 for i in range(25)]
    decision, details = engine.get_decision(bullish_series)
    assert decision == "buy"
    assert details["composite_score"] > 0.2
    assert "weights" in details
    assert "signals" in details

def test_ai_decision_engine_bearish():
    engine = AIDecisionEngine()
    bearish_series = [1.0900 - i * 0.0005 for i in range(25)]
    decision, details = engine.get_decision(bearish_series)
    assert decision == "sell"
    assert details["composite_score"] < -0.2

def test_ai_decision_engine_neutral():
    engine = AIDecisionEngine()
    flat_series = [1.0850] * 25
    decision, details = engine.get_decision(flat_series)
    assert decision == "hold"
    assert -0.2 <= details["composite_score"] <= 0.2

def test_weight_customization():
    engine = AIDecisionEngine()
    # Force heavy weight on short term
    engine.weights = {"short_term": 1.0, "medium_term": 0.0, "long_term": 0.0}
    bullish_short = [1.0800, 1.0801, 1.0800, 1.0805, 1.0815]
    decision, details = engine.get_decision(bullish_short)
    assert decision == "buy"
