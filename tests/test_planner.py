"""Tests for trade planner constraints (long-term >= 365 days), geopolitical scaling, and analog quantiles."""

import datetime as dt

import numpy as np
import pandas as pd

from crypto_oracle.analytics.analogs import find_historical_analogs
from crypto_oracle.analytics.backtest import run_backtests
from crypto_oracle.analytics.indicators import build_technical_snapshot, compute_cycle_context, compute_indicators
from crypto_oracle.analytics.planner import build_trade_plans
from crypto_oracle.models import GeopoliticalReport, SentimentReport


def _scored_history(n: int = 900):
    rng = np.random.default_rng(7)
    dates = pd.date_range("2024-01-01", periods=n, freq="D").strftime("%Y-%m-%d")
    close = 25000.0 * np.exp(np.cumsum(rng.normal(0.001, 0.03, size=n)))
    df = pd.DataFrame(
        {
            "date": dates,
            "open": close * 0.995,
            "high": close * 1.03,
            "low": close * 0.97,
            "close": close,
            "volume": rng.uniform(1e9, 5e9, size=n),
        }
    )
    ind = compute_indicators(df)
    fng = pd.DataFrame({"date": dates, "fng_value": rng.integers(15, 85, size=n)})
    scored, bts, _ = run_backtests(ind, fng, {}, fx_rate=1.0)
    return ind, scored, bts


def _make_geo(index: float, tier: str) -> GeopoliticalReport:
    return GeopoliticalReport(
        risk_index=index,
        risk_tier=tier,
        headline_score=index,
        macro_confirmation_score=index,
        category_scores={"war_conflict": index, "blockade_trade": index, "sanctions_controls": index, "macro_political": index},
        category_labels={},
    )


def _make_sent() -> SentimentReport:
    return SentimentReport(
        composite_score=-10.0,
        composite_label="Neutral",
        fear_greed_current=30,
        fear_greed_label="Fear",
        news_sentiment_score=-5.0,
        news_article_count=10,
        bullish_count=3,
        bearish_count=4,
        neutral_count=3,
    )


def test_long_term_exit_at_least_365_days_after_entry():
    ind, scored, bts = _scored_history(900)
    tech = build_technical_snapshot(ind)
    cycle = compute_cycle_context(str(ind["date"].iloc[-1]))
    analog_s = find_historical_analogs(scored, 30)
    analog_l = find_historical_analogs(scored, 365)

    short_p, long_p = build_trade_plans(scored, tech, cycle, _make_sent(), _make_geo(45, "ELEVATED"), bts, analog_s, analog_l)
    lt_entry = dt.date.fromisoformat(long_p.entry_date_start)
    lt_exit = dt.date.fromisoformat(long_p.exit_date_start)
    assert (lt_exit - lt_entry).days >= 365
    assert long_p.holding_days_min >= 365
    assert short_p.stop_loss_price < short_p.entry_price < short_p.exit_price
    assert long_p.stop_loss_price < long_p.entry_price < long_p.exit_price


def test_high_geopolitical_risk_reduces_size_and_confidence():
    ind, scored, bts = _scored_history(900)
    tech = build_technical_snapshot(ind)
    cycle = compute_cycle_context(str(ind["date"].iloc[-1]))
    analog_s = find_historical_analogs(scored, 30)
    analog_l = find_historical_analogs(scored, 365)

    s_low, l_low = build_trade_plans(scored, tech, cycle, _make_sent(), _make_geo(12, "LOW"), bts, analog_s, analog_l)
    s_high, l_high = build_trade_plans(scored, tech, cycle, _make_sent(), _make_geo(84, "CRITICAL"), bts, analog_s, analog_l)

    assert s_high.suggested_position_size_pct < s_low.suggested_position_size_pct
    assert l_high.suggested_position_size_pct < l_low.suggested_position_size_pct
    assert s_high.confidence_pct < s_low.confidence_pct
    assert s_high.entry_price <= s_low.entry_price


def test_analog_quantiles_monotonic():
    _, scored, _ = _scored_history(900)
    a = find_historical_analogs(scored, horizon_days=30, k=15)
    assert a["available"] is True
    assert a["p10_pct"] <= a["p25_pct"] <= a["p50_pct"] <= a["p75_pct"] <= a["p90_pct"]
