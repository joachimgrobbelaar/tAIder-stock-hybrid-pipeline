# Project: Advanced Repo Integration

## Architecture
The system overhauls the automated trading bot at `/home/m/tAIder_agent` by integrating 5 external repositories from `/home/m/tAIder/`:
1. **Network / Broker Layer (`ws_client.py`)**: Direct WebSocket client based on `/home/m/tAIder/ExpertOptionApi-master`. Replaces Playwright headless browser (`scraper.py`) with binary URL-encoded WebSocket framing (`opcode=2`), reusing the active session token from `storage_state.json`. Enforces strict demo mode at protocol level (`is_demo: 1`).
2. **Sentiment Analysis Engine (`sentiment_engine.py`)**: Derived from `/home/m/tAIder/stocksight-master`. Computes blended TextBlob/VADER financial polarity and applies exponential time decay ($\tau \in \{15\text{m}, 45\text{m}, 90\text{m}\}$) for multi-interval trade weighting, with async headline polling.
3. **Advanced Pattern Prediction Engine (`pattern_engine.py` + `ai_logic.py`)**: Multi-agent ensemble adapted from `/home/m/tAIder/Vibe-Trading-main`. Replaces simplistic EMA crossovers with a 3-agent ensemble (Classic TA Trend/Slope, Wilder Reversal/Candlestick, SMC Fair Value Gaps) synthesized by a Consensus Judge, combined with sentiment scores.
4. **Enhanced UI Dashboard (`app.py` + `templates/index.html`)**: Reactive web interface integrating `/home/m/tAIder/Fintech-NonMql-master` (Vue strategy controls) and `/home/m/tAIder/Stock-Trading-Visualization-master` (dark-theme cumulative equity curves with callout badges and Level 2 order book depth ladder on port 5000).
5. **Data & Execution Persistence (`db.py`)**: Thread-safe SQLite persistence layer with WAL mode and schema compatibility for enriched trade telemetry (sentiment scores, pattern resonance, execution timestamps).

```
                      ┌──────────────────────────────────────────────┐
                      │             ExpertOption Server              │
                      │  (wss://fr24g1eu.expertoption.com/ opcode=2) │
                      └──────────────────────▲───────────────────────┘
                                             │
                       WebSocket (is_demo=1) │ Real-time ticks & Order Ack
                                             │
┌─────────────────────────┐           ┌──────▼───────────────────────┐
│     stocksight-master   │           │     ExpertOption WebSocket   │
│ (News/Financial NLP     │           │   Client (ws_client.py)      │
│  Exponential Time Decay)│           │ (Replaces scraper.py)        │
└───────────┬─────────────┘           └──────────────┬───────────────┘
            │                                        │
   Sentiment Score (15m/45m/90m)            Price Ticks / Execution Ack
            │                                        │
            ▼                                        ▼
┌────────────────────────────────────────────────────────────────────┐
│                  AI Decision Engine (ai_logic.py)                  │
│  - Vibe-Trading 3-Agent Ensemble (Classic, Wilder, SMC)            │
│  - Consensus Judge (Resonance & Alignment)                         │
│  - Multi-Timeframe Fused Decision (Technical + Sentiment)          │
│  - 9router Local Proxy Auto-Fallback                               │
└─────────────────────────────────┬──────────────────────────────────┘
                                  │
                          Signal (BUY/SELL/HOLD)
                                  │
                                  ▼
┌─────────────────────────────────┴──────────────────────────────────┐
│             Trading Scheduler / Loop (trading_loop.py)             │
│   - Validates Demo Safety Assertions                               │
│   - Dispatches Binary WebSocket Trade via ws_client                │
│   - Records Full Telemetry to database.sqlite (db.py)              │
└─────────────────────────────────┬──────────────────────────────────┘
                                  │
                                  ▼
┌─────────────────────────────────┴──────────────────────────────────┐
│                    Flask Service (app.py : 5000)                   │
│   - GET /api/stats (Cumulative equity, win rate, trade audit)      │
│   - GET /api/signals (Technical + Sentiment breakdown)             │
│   - GET /api/orderbook (Level 2 Bid/Ask ladder + depth)            │
│   - GET /api/health (Demo check & system status)                   │
│   - GET / (Modern Vue Dashboard: Fintech UI + Matplotlib style)    │
└────────────────────────────────────────────────────────────────────┘
```

---

## Feature Inventory
| # | Feature | Description | Milestone | Source |
|---|---------|-------------|-----------|--------|
| F1 | Token Extraction & Auto-Auth | Load active 32-hex token from `storage_state.json` / cookies without browser login | M1 | Survey / ExpertOptionApi |
| F2 | WebSocket Protocol Handler | Binary frames (`opcode=2`), URL-encoded JSON, regional fallback, ping keepalive | M1 | Survey / ExpertOptionApi |
| F3 | Strict Demo Protocol Enforcement | Transmit `setContext` (`is_demo: 1`), assert `is_demo: 1` in `buyOption`, fail-closed abort | M1 | Survey / ORIGINAL_REQUEST |
| F4 | Real-time Market Quote Streaming | Subscribe to asset candles/ticks via WebSocket to stream live prices to decision engine | M1 | Survey / ExpertOptionApi |
| F5 | Browserless Demo Trade Execution | Execute Call/Put binary options via WebSocket payload and return execution receipt | M1 | Survey / ExpertOptionApi |
| F6 | Financial Sentiment Scoring | Financial lexicon analyzer computing blended TextBlob/VADER polarity [-1.0, 1.0] | M2 | Survey / stocksight |
| F7 | Multi-Interval Sentiment Decay | Exponential time decay ($\lambda_k = \ln 2 / \tau_k$) for 15m (forex), 45m (crypto), 90m (stocks) | M2 | Survey / stocksight |
| F8 | Async News Ingestion & Cache | Background RSS/news headline fetching decoupled from sub-50ms tick evaluation budget | M2 | Survey / stocksight |
| F9 | Vibe-Trading Multi-Agent Ensemble | 3-agent technical panel (Classic Trend/Slope, Wilder Reversal/Candlestick, SMC FVG) | M3 | Survey / Vibe-Trading |
| F10 | Pattern Consensus Judge | Weighted resonance scoring aggregating technical agents and sentiment scores | M3 | Survey / Vibe-Trading |
| F11 | 9router LLM Auto-Routing Hook | Optional integration with local 9router proxy (`http://127.0.0.1:20128/v1`) | M3 | Survey / ORIGINAL_REQUEST |
| F12 | Level 2 Order Book Endpoint | `GET /api/orderbook` in `app.py` returning real-time bids, asks, spread, and depth | M4 | Survey / Stock-Trading-Vis |
| F13 | StockTradingGraph Visual Styling | Dark-theme cumulative equity curve with `#27A59A`/`#EF534F`, net worth badge, drawdowns | M4 | Survey / Stock-Trading-Vis |
| F14 | Vue Reactive Dashboard UI | Fintech-NonMql strategy cards, order book depth ladder, and timeframe controls on port 5000 | M4 | Survey / Fintech-NonMql |
| F15 | DOM Token Test Compatibility | Preserve `"STRICT DEMO MODE ENFORCED"`, `id="equityChart"`, `"AI Multi-Timeframe Signals"` | M4 | Survey / test_dashboard.py |
| F16 | End-to-End Execution & Verification | 100% passing test suite, live WebSocket demo execution logs, UI verified on port 5000 | M5 | Acceptance Criteria |

---

## Milestones
| # | Name | Scope | Dependencies | Status |
|---|------|-------|-------------|--------|
| M1 | ExpertOption API WebSocket Integration (R1) | Implement `ws_client.py` and adapter in `scraper.py` using `ExpertOptionApi-master`; verify zero-browser token auth, candle streaming, and demo trade execution | none | PLANNED |
| M2 | Market Sentiment Analysis (R2) | Implement `sentiment_engine.py` using `stocksight-master`; exponential decay for 15m/45m/90m; async news polling | none | PLANNED |
| M3 | Advanced Pattern Prediction (R3) | Implement `pattern_engine.py` and upgrade `ai_logic.py` using `Vibe-Trading-main`; 3-agent ensemble, judge scoring, sentiment fusion, 9router hook | M2 | PLANNED |
| M4 | Enhanced UI Visualization (R4) | Upgrade `templates/index.html` and `app.py` (`/api/orderbook`); integrate Fintech-NonMql Vue controls and StockTradingGraph dark styling | none | PLANNED |
| M5 | E2E Integration & Dual Track Verification | Run full pytest suite, execute end-to-end demo trade via WebSocket, verify dashboard rendering on port 5000, and complete adversarial & forensic audit gates | M1, M2, M3, M4 | PLANNED |

---

## Interface Contracts

### 1. `ws_client.py` / `scraper.py` ↔ `trading_loop.py` / `scheduler.py`
```python
class ExpertOptionTrader:
    def __init__(self, token: Optional[str] = None, headless: bool = True):
        ...
    def verify_demo_mode(self) -> bool:
        """Returns True if demo mode is verified at protocol level; raises SafetyAbortException if real funds detected."""
    def execute_trade(self, action: str, amount: float = 50.0, asset: str = "EUR/USD") -> Dict[str, Any]:
        """
        Executes Call (BUY) or Put (SELL) demo trade via WebSocket payload.
        Returns: {
            "status": "success",
            "action": "BUY" | "SELL",
            "amount": float,
            "asset": str,
            "balance_before": float,
            "balance_after": float,
            "deal_id": str | int,
            "timestamp": str (ISO)
        }
        """
    def get_latest_price(self, asset: str = "EUR/USD") -> float:
        """Returns the latest streamed market quote from WebSocket."""
```

### 2. `sentiment_engine.py` ↔ `ai_logic.py`
```python
class SentimentEngine:
    def get_sentiment(self, asset: str = "EUR/USD", timeframe_min: int = 15) -> Dict[str, Any]:
        """
        Returns: {
            "score": float [-1.0, 1.0],
            "raw_polarity": float,
            "decayed_score": float,
            "half_life_min": int,
            "label": "positive" | "negative" | "neutral",
            "source_count": int,
            "timestamp": str
        }
        """
```

### 3. `pattern_engine.py` ↔ `ai_logic.py`
```python
class MultiAgentPatternEngine:
    def evaluate(self, prices: List[float]) -> Dict[str, Any]:
        """
        Returns: {
            "classic_trend": {"score": float, "slope": float, "regime": str},
            "wilder_reversal": {"score": float, "rsi": float, "divergence": str},
            "smc_structure": {"score": float, "fvg_detected": bool, "order_block": str},
            "consensus_score": float [-1.0, 1.0],
            "resonance": float [0.0, 1.0]
        }
        """
```

### 4. `ai_logic.py` (Composite Output) ↔ `app.py` & `db.py`
```python
class AIDecisionEngine:
    def calculate_decision(self, prices: Optional[List[float]] = None, asset: str = "EUR/USD") -> Dict[str, Any]:
        """
        Returns: {
            "decision": "buy" | "sell" | "hold",
            "composite_score": float [-1.0, 1.0],
            "technical_score": float [-1.0, 1.0],
            "sentiment_score": float [-1.0, 1.0],
            "signals": {
                "short_term": float,   # 15m
                "medium_term": float,  # 45m
                "long_term": float     # 90m
            },
            "pattern_analysis": Dict,
            "sentiment_analysis": Dict,
            "weights": Dict,
            "timestamp": str
        }
        """
```

### 5. `app.py` ↔ Enhanced Web Dashboard
- `GET /api/stats`: Summary KPIs, win rate, PnL history, recent trades.
- `GET /api/signals`: Live AI decision breakdown (technical + sentiment).
- `GET /api/orderbook`: Level 2 bids, asks, spread, mid-price, and cumulative market depth.
- `GET /api/health`: Fail-closed demo verification and database status.
- `GET /`: Serves Vue reactive dashboard adhering to `StockTradingGraph` dark palette and preserving critical DOM tokens.

---

## Code Layout
```
/home/m/tAIder_agent/
├── ws_client.py              # New WebSocket client based on ExpertOptionApi-master
├── scraper.py                # Drop-in adapter replacing Playwright with ws_client
├── sentiment_engine.py       # Sentiment analysis engine based on stocksight-master
├── pattern_engine.py         # Multi-agent pattern model based on Vibe-Trading-main
├── ai_logic.py               # Updated AI decision engine fusing patterns + sentiment
├── app.py                    # Flask server with new /api/orderbook endpoint
├── templates/
│   └── index.html            # Enhanced dashboard (Vue + Chart.js + OrderBook)
├── db.py                     # SQLite persistence layer (thread-safe WAL mode)
├── trading_loop.py           # Trading loop calling ws_client and AIDecisionEngine
├── scheduler.py              # Scheduled execution orchestrator
├── config.json               # Multi-interval and weight configuration
├── tests/
│   ├── test_ws_client.py     # New tests for WebSocket client and demo safety
│   ├── test_sentiment.py     # New tests for sentiment engine & time decay
│   ├── test_pattern_ai.py    # New tests for multi-agent pattern models
│   ├── test_dashboard.py     # Tests for Flask API & required DOM tokens
│   ├── test_ai_logic.py      # Tests for AI decision engine
│   └── ...                   # Existing 56 tests preserved
```
