"""Unit tests for technical indicators, support/resistance clustering, and halving cycle context."""

import numpy as np
import pandas as pd

from crypto_oracle.analytics.indicators import (
    build_technical_snapshot,
    compute_cycle_context,
    compute_indicators,
    compute_support_resistance,
)


def _make_sample_ohlcv(n: int = 320, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2024-01-01", periods=n, freq="D").strftime("%Y-%m-%d")
    returns = rng.normal(0.001, 0.03, size=n)
    close = 30000.0 * np.exp(np.cumsum(returns))
    high = close * (1.0 + rng.uniform(0.005, 0.035, size=n))
    low = close * (1.0 - rng.uniform(0.005, 0.035, size=n))
    open_ = close * (1.0 + rng.normal(0.0, 0.008, size=n))
    vol = rng.uniform(1e9, 4e9, size=n)
    return pd.DataFrame({"date": dates, "open": open_, "high": high, "low": low, "close": close, "volume": vol})


def test_indicator_bounds_and_presence():
    df = _make_sample_ohlcv(320)
    ind = compute_indicators(df)
    for col in ("ema_20", "sma_50", "sma_200", "mayer_multiple", "rsi_14", "macd", "atr_14", "bb_upper", "bb_lower", "adx_14"):
        assert col in ind.columns
    valid_rsi = ind["rsi_14"].dropna()
    assert not valid_rsi.empty
    assert (valid_rsi >= 0.0).all() and (valid_rsi <= 100.0).all()
    assert (ind["atr_14"].dropna() > 0.0).all()
    assert (ind["bb_upper"].dropna() >= ind["bb_lower"].dropna()).all()


def test_support_resistance_ordered():
    df = compute_indicators(_make_sample_ohlcv(300))
    px = float(df["close"].iloc[-1])
    sr = compute_support_resistance(df, current_price=px)
    assert len(sr["supports"]) >= 2
    assert len(sr["resistances"]) >= 2
    assert all(s < px for s in sr["supports"])
    assert all(r > px for r in sr["resistances"])


def test_cycle_context_after_2024_halving():
    ctx = compute_cycle_context("2026-12-30")
    assert ctx["last_halving_date"] == "2024-04-20"
    assert ctx["days_since_halving"] > 900
    assert 0 <= ctx["cycle_progress_pct"] <= 100


def test_technical_snapshot_fx_scaling():
    df = compute_indicators(_make_sample_ohlcv(260))
    s_usd = build_technical_snapshot(df, fx_rate=1.0)
    s_inr = build_technical_snapshot(df, fx_rate=90.0)
    assert abs(s_inr["close"] - s_usd["close"] * 90.0) < 0.05
