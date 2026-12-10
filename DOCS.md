# trAIda.io — User Documentation & Interactive Tutorial

## Quickstart Tutorial (6 Steps)
1. **Create Your Account (Cognito Auth):** Click **Sign In** → **Sign Up (Free Tier)**, enter your email & password (or use Google / Microsoft / Apple OAuth), accept the Terms & Conditions and telemetry disclosure, and receive **100 Free Credits** + your Welcome Email.
2. **Select Your Signal Engines:** In the **Hybrid Engine Matrix**, toggle any combination of the 5 color-coded engines (all 5, a single engine, or a custom subset). Priority weights automatically normalize across checked modules.
3. **Tune News Cadence & Hybrid Lag:** Set **News Poll (h)** (default `3h` via AWS Lambda + EventBridge), **Stock Update (h)** (your decision horizon), **Hybrid Lag (h)** (attenuation window), and **Daily Baseline W** (weight on 7-day rolling sentiment).
4. **Read Value Impact & Train Your Profile:** Select a ticker (`AAPL`, `MSFT`, `NVDA`, `GOOGL`, `TSLA`, `EUR/USD`, `BTC/USD`) to see whether open news is **Adding Value** or **Taking Away Value** (`ΔS` Narrative Shift after >0.92 cosine reprint deduplication in Amazon S3 Vectors). Click **+ Like** / **- Dislike** to save your preferences to DynamoDB.
5. **Scale Tiers or Top Up Credits:** Open **Plans & Credits** to upgrade to **Pulse (R349/mo)**, **Quant (R999/mo)**, or **Institutional (R3,499/mo)**, or purchase one-time prepaid credit packs (`+250 / R89`, `+1,000 / R269`, `+5,000 / R1,099`) via Paystack (Squigl).
6. **AI Agent Trade Automation (2 Stages):**
   - **Stage 1 — Demo Automation & MCP Agent Control (Live Now):** Connect any AI agent (`agy`, Codex, Claude, or custom bots) via `traida-mcp` (`traida_get_hybrid_signal`, `traida_configure_engines`, `traida_get_stats`) while `STRICT DEMO MODE ENFORCED` protects real funds. Validate win rate, equity curves, and engine weights risk-free.
   - **Stage 2 — Live Broker Execution (Copilot or Full-Auto):** Once validated, link a broker execution adapter (e.g., Alpaca Paper/Live or Interactive Brokers) with encrypted user API keys in AWS Secrets Manager. Choose **Copilot Mode** (1-click Approve/Reject tickets via Dashboard/Telegram) or **Full-Auto Mode** guarded by hard risk circuit breakers (max position size, daily drawdown stop, per-ticker cap, and instant kill switch).

## Color-Coded Signal Engines
- `#38BDF8` **Classic Technical:** EMA(3/7/15) crossover, slope, and short-term momentum.
- `#A855F7` **Wilder & SMC Structure:** Wilder 14-period RSI + Fair Value Gaps (FVG) & Order Block bias.
- `#F59E0B` **Stocksight Lexicon Decay:** Fast financial polarity weighted by exponential half-life decay.
- `#10B981` **Hybrid News Vector (ΔS):** Google News RSS + Yahoo Finance → Amazon S3 Vectors cosine reprint dedup (`>0.92` dropped) → Forward-Looking Statement (FLS) multiplier → 7-day Narrative Shift.
- `#F43F5E` **SEC EDGAR Catalysts:** Recent 8-K material events and Form 4 insider buying/selling bias.

## REST API Reference
- `GET /api/health` — Service & demo-mode health check
- `GET /api/hybrid?asset=AAPL` — Color-coded 5-engine fusion, Narrative Shift, and value impact
- `GET/POST /api/config` — Read/update engine checkboxes, weights, and hybrid lag settings
- `POST /api/hybrid/sync` — Push live snapshot to AWS S3 & Hugging Face mirror bucket
- `POST /api/auth/signup | /login | /confirm | /logout` — Amazon Cognito auth
- `GET/POST /api/user/preferences` & `POST /api/telemetry` — DynamoDB profile & consent-gated telemetry
- `GET /api/billing/plans` & `POST /api/billing/paystack/initialize` — Paystack checkout (Squigl)
