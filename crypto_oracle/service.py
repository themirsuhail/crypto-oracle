"""Orchestration pipeline connecting live data fetchers with the full quantitative & risk analytics stack."""

from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List

import numpy as np
import pandas as pd

from crypto_oracle.analytics.analogs import find_historical_analogs
from crypto_oracle.analytics.backtest import run_backtests
from crypto_oracle.analytics.geopolitics import analyze_geopolitics
from crypto_oracle.analytics.indicators import (
    build_technical_snapshot,
    compute_cycle_context,
    compute_indicators,
)
from crypto_oracle.analytics.planner import build_trade_plans
from crypto_oracle.analytics.sentiment_nlp import analyze_sentiment
from crypto_oracle.cache import DiskCache
from crypto_oracle.config import DEFAULT_FEE_PCT, DEFAULT_SLIPPAGE_PCT
from crypto_oracle.data_sources.macro import fetch_macro_series
from crypto_oracle.data_sources.market import (
    fetch_fx_rate,
    fetch_ohlcv_history,
    resolve_asset,
)
from crypto_oracle.data_sources.news import fetch_news_and_geopolitics
from crypto_oracle.data_sources.sentiment import fetch_fear_and_greed_history
from crypto_oracle.models import AssetSummary, FullAnalysisReport, SourceStatus

DISCLAIMER = (
    "Educational and quantitative research tool only — NOT financial or investment advice. "
    "Backtests, historical analogs, and projected entry/exit windows rely on past data and "
    "public headlines; cryptocurrency markets carry extreme volatility and loss risk."
)


def _round_px(val: float, digits: int = 2) -> float:
    if val >= 1000:
        return round(val, 2)
    if val >= 10:
        return round(val, 3)
    if val >= 0.1:
        return round(val, 4)
    return round(val, max(digits, 6))


def _build_chart_series(df_scored: pd.DataFrame, fx_rate: float) -> List[Dict[str, Any]]:
    """Produce a compact full-history series for smooth interactive charting."""
    n = len(df_scored)
    max_pts = 720
    step = max(1, n // max_pts)
    indices = list(range(0, n, step))
    if indices and indices[-1] != n - 1:
        indices.append(n - 1)

    out: List[Dict[str, Any]] = []
    for i in indices:
        r = df_scored.iloc[i]
        out.append(
            {
                "date": str(r["date"]),
                "close": _round_px(float(r["close"]) * fx_rate),
                "high": _round_px(float(r["high"]) * fx_rate),
                "low": _round_px(float(r["low"]) * fx_rate),
                "sma_50": _round_px(float(r["sma_50"]) * fx_rate) if pd.notna(r.get("sma_50")) else None,
                "sma_200": _round_px(float(r["sma_200"]) * fx_rate) if pd.notna(r.get("sma_200")) else None,
                "volume": round(float(r["volume"]), 2) if pd.notna(r.get("volume")) else 0.0,
                "fng": int(r["fng_value"]) if pd.notna(r.get("fng_value")) else None,
                "rsi_14": round(float(r["rsi_14"]), 1) if pd.notna(r.get("rsi_14")) else None,
                "mayer": round(float(r["mayer_multiple"]), 2) if pd.notna(r.get("mayer_multiple")) else None,
                "short_score": round(float(r["short_score"]), 1) if pd.notna(r.get("short_score")) else 0.0,
                "long_score": round(float(r["long_score"]), 1) if pd.notna(r.get("long_score")) else 0.0,
            }
        )
    return out


def _pct_change(series: pd.Series, days: int) -> float | None:
    if len(series) <= days:
        return None
    prev = float(series.iloc[-1 - days])
    curr = float(series.iloc[-1])
    if prev <= 0:
        return None
    return round(((curr / prev) - 1.0) * 100.0, 2)


def run_full_analysis(
    symbol: str,
    currency: str = "USD",
    force_refresh: bool = False,
    fee_pct: float = DEFAULT_FEE_PCT,
    slippage_pct: float = DEFAULT_SLIPPAGE_PCT,
    cache_dir: str | None = None,
) -> FullAnalysisReport:
    """Execute the full live data fetch + quantitative + sentiment + geopolitical analysis pipeline."""
    cache = DiskCache(cache_dir)
    ccy = (currency or "USD").strip().upper()
    if ccy not in ("USD", "INR", "EUR", "GBP"):
        ccy = "USD"

    spec = resolve_asset(symbol, cache=cache)

    # Fetch all independent external feeds in parallel
    with ThreadPoolExecutor(max_workers=5) as pool:
        f_ohlcv = pool.submit(fetch_ohlcv_history, spec, cache, force_refresh)
        f_macro = pool.submit(fetch_macro_series, cache, force_refresh)
        f_fng = pool.submit(fetch_fear_and_greed_history, cache, force_refresh)
        f_news = pool.submit(fetch_news_and_geopolitics, spec, cache, force_refresh)
        f_fx = pool.submit(fetch_fx_rate, ccy, cache, force_refresh)

        df_raw, meta, market_statuses = f_ohlcv.result()
        macro_bundle, macro_status = f_macro.result()
        fng_df, fng_status = f_fng.result()
        crypto_news, geo_news, news_statuses = f_news.result()
        fx_rate, fx_status = f_fx.result()

    if df_raw.empty or len(df_raw) < 15:
        raise ValueError(
            f"Could not load sufficient historical price data for '{symbol}' "
            f"(ticker attempted: {spec.yahoo_ticker}). Verify the ticker symbol or network access."
        )

    sources: List[SourceStatus] = [*market_statuses, macro_status, fng_status, *news_statuses, fx_status]
    if fx_status.status == "UNAVAILABLE":
        ccy = "USD"
        fx_rate = 1.0

    # 1. Technical indicators & cycle context
    df_ind = compute_indicators(df_raw)
    tech = build_technical_snapshot(df_ind, fx_rate=fx_rate)
    cycle = compute_cycle_context(str(df_ind["date"].iloc[-1]))

    # 2. Strict causal backtests (Short-Term & Long-Term >= 365d) + Oracle benchmark
    df_scored, backtests, oracles = run_backtests(
        df_ind=df_ind,
        fng_df=fng_df,
        macro_bundle=macro_bundle,
        fee_pct=fee_pct,
        slippage_pct=slippage_pct,
        fx_rate=fx_rate,
    )

    # 3. Sentiment (Fear & Greed + NLP news polarity)
    sentiment = analyze_sentiment(crypto_news, fng_df)

    # 4. Geopolitical Volatility (Wars, Blockades, Sanctions, Sovereign shocks + Macro stress)
    geopolitics = analyze_geopolitics(geo_news, macro_bundle, df_ind)

    # 5. Historical regime analog matching (30d & 365d empirical distributions)
    analog_short = find_historical_analogs(df_scored, horizon_days=30, k=18, min_separation_days=25, fx_rate=fx_rate)
    analog_long = find_historical_analogs(df_scored, horizon_days=365, k=18, min_separation_days=45, fx_rate=fx_rate)

    # 6. Synthesize backed Short-Duration & Long-Duration (>=365d) trade plans
    live_count = sum(1 for s in sources if s.status in ("LIVE", "CACHED", "FALLBACK"))
    short_plan, long_plan = build_trade_plans(
        df_scored=df_scored,
        tech=tech,
        cycle=cycle,
        sentiment=sentiment,
        geo=geopolitics,
        backtests=backtests,
        analog_short=analog_short,
        analog_long=analog_long,
        fx_rate=fx_rate,
        live_sources_count=live_count,
        currency=ccy,
    )

    # Asset summary
    closes = df_ind["close"]
    curr_usd = float(closes.iloc[-1])
    ath_idx = int(np.argmax(df_ind["high"].values))
    atl_idx = int(np.argmin(df_ind["low"].values))
    ath_usd = float(df_ind["high"].iloc[ath_idx])
    atl_usd = float(df_ind["low"].iloc[atl_idx])

    summary = AssetSummary(
        symbol=spec.symbol,
        name=str(meta.get("name") or spec.name),
        yahoo_ticker=spec.yahoo_ticker,
        coingecko_id=spec.coingecko_id,
        current_price_usd=_round_px(curr_usd),
        current_price=_round_px(curr_usd * fx_rate),
        currency=ccy,
        fx_rate=round(fx_rate, 4),
        change_24h_pct=_pct_change(closes, 1),
        change_7d_pct=_pct_change(closes, 7),
        change_30d_pct=_pct_change(closes, 30),
        change_365d_pct=_pct_change(closes, 365),
        ath_price=_round_px(ath_usd * fx_rate),
        ath_date=str(df_ind["date"].iloc[ath_idx]),
        drawdown_from_ath_pct=round(((curr_usd / max(ath_usd, 1e-9)) - 1.0) * 100.0, 2),
        atl_price=_round_px(atl_usd * fx_rate),
        atl_date=str(df_ind["date"].iloc[atl_idx]),
        history_start=str(df_ind["date"].iloc[0]),
        history_end=str(df_ind["date"].iloc[-1]),
        history_days=int(len(df_ind)),
        market_cap_usd=meta.get("market_cap_usd"),
        volume_24h_usd=meta.get("volume_24h_usd"),
    )

    chart_series = _build_chart_series(df_scored, fx_rate=fx_rate)

    return FullAnalysisReport(
        generated_at=dt.datetime.now(dt.timezone.utc).isoformat(),
        disclaimer=DISCLAIMER,
        asset=summary,
        currency=ccy,
        fx_rate_usd_to_currency=round(fx_rate, 4),
        sources=sources,
        technical_snapshot=tech,
        cycle_context=cycle,
        short_term_plan=short_plan,
        long_term_plan=long_plan,
        backtests=backtests,
        analogs={"short_30d": analog_short, "long_365d": analog_long},
        sentiment=sentiment,
        geopolitics=geopolitics,
        chart_series=chart_series,
        oracle_benchmarks=oracles,
    )
