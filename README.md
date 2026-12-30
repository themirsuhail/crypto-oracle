# Crypto Oracle

Accuracy-focused Python web application and CLI for analyzing cryptocurrency **full price history**, **internet news**, **market sentiment**, and **global geopolitical volatility** (wars, blockades, tariffs, sanctions, and sovereign crises).

Generates backed **Short-Duration (Tactical Swing)** and **Long-Duration (1+ Year Cycle, strictly ≥ 365 days)** entry/exit date windows, price zones, targets, stop-losses, and transparent analytical evidence — **with strict zero-lookahead walk-forward backtesting**.

> **Disclaimer:** Educational and quantitative research tool only — **not financial or investment advice**. Past backtests, historical analogs, and headline-derived risk indices do not guarantee future market performance.

---

## Key Features

- **Full Daily Historic Market Data** (no API key required)
  - Primary: Yahoo Finance daily OHLCV (e.g., BTC-USD back to `2014-09-17`, ETH-USD back to `2017-11-09`)
  - Fallbacks: Binance public klines (where available regionally) → CoinGecko 365-day daily series → stale TTL cache
  - Live coin search via CoinGecko & live FX conversion (`USD`, `INR`, `EUR`, `GBP`) via Frankfurter
- **Strict No-Lookahead Quantitative Engine**
  - Wilder `RSI(14)`, `MACD(12,26,9)`, `Bollinger Bands(20,2)`, Wilder `ATR(14)`, `ADX(14)`, `EMA20`, `SMA50`, `SMA200`, `Mayer Multiple`, `OBV`, realized volatility (`30d`/`90d`), `365d` drawdown & range position, and clustered pivot Support/Resistance levels
  - Next-day-open execution backtester with configurable fees (`0.10%/side`) and slippage (`0.05%/side`)
  - Chronological **70% In-Sample / 30% Out-of-Sample** validation + Alpha vs Buy & Hold + Sharpe/Sortino/Profit Factor/Max Drawdown
  - Separate **Oracle Hindsight Benchmark** (clearly labeled theoretical ceiling, never mixed with causal results)
  - **Truncation-invariance tested** in `tests/test_no_lookahead.py`
- **Market Sentiment Fusion**
  - Full historical **Crypto Fear & Greed Index** (Alternative.me, back to Feb 2018) integrated causally into backtesting
  - Live internet news via Google News RSS, CoinTelegraph RSS, and Decrypt RSS with deduplication, recency-decay weighting (36h half-life), and VADER + crypto-finance lexicon scoring
- **World Political Volatility / Geopolitical Risk Index (0–100)**
  - Monitors 4 pillars live: **Wars & Armed Conflict**, **Blockades & Trade Shocks** (Strait of Hormuz, Red Sea, tariffs, embargoes), **Sanctions & Capital Controls** (OFAC, SWIFT, export/crypto bans), and **Sovereign & Macro-Political Stress**
  - Cross-confirms headlines using live macro markets: **`^VIX`**, **Crude Oil (`CL=F`)**, **Gold (`GC=F`)**, **US Dollar Index (`DXY`)**, and **S&P 500 (`^GSPC`)**
  - Computes **dynamic historical shock event studies** (COVID lockdown, Ukraine war, SVB banking crisis, Middle East escalation, Red Sea blockade, tariff shocks) showing how *that specific coin* actually reacted
  - Directly adjusts entry bid discounts, position-size caps, stop-loss ATR buffers, and calibrated confidence scores
- **Empirical Historical Analog Matching**
  - k-NN search across distinct past regimes matched on RSI, Mayer Multiple, 365d drawdown, volatility, 90d return, and Fear & Greed
  - Outputs empirical `P10 / P25 / P50 (median) / P75 / P90` forward return distributions for **30d** and **365d** horizons
- **Dual Entry / Exit Plans**
  - **Short-Duration (Tactical Swing):** ~7–65 day horizon
  - **Long-Duration (1+ Year Cycle):** exit window strictly enforced **≥ 365 days** after entry date
- **Zero-CDN Interactive Web Dashboard**
  - Pure FastAPI + Vanilla HTML/CSS/JS with HiDPI HTML5 Canvas charts, hover crosshairs, overlays, live search, news/geopolitics tabs, and CSV trade exports

---

## Quick Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Start the web dashboard
python -m crypto_oracle serve --port 8000
# Open http://localhost:8000 in your browser
```

### CLI Usage (Headless / Antigravity)

```bash
python -m crypto_oracle analyze BTC
python -m crypto_oracle analyze ETH --currency INR --refresh --export eth_report.json
```

### Run Verification Tests

```bash
pytest -v
```

---

## Cloud Hosting (24/7 Web Browser Access)

Antigravity sessions provide live preview while active; for permanent public browser access, push this repo to GitHub and deploy:

1. **Render.com (recommended free tier):** Connect this GitHub repo → **New Blueprint** → Render reads `render.yaml` automatically.
2. **Docker (any VPS / Fly.io / Railway):**
   ```bash
   docker build -t crypto-oracle .
   docker run -p 8000:8000 crypto-oracle
   ```

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/health` | Health check |
| `GET` | `/api/coins` | Popular cryptocurrency catalog |
| `GET` | `/api/search?q=sol` | Live CoinGecko ticker search |
| `GET` | `/api/analyze/{symbol}?currency=USD&refresh=false` | Full analysis JSON report |
| `GET` | `/api/analyze/{symbol}/trades.csv?horizon=short_term` | Export backtest trade log CSV |
