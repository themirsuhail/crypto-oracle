"""Truncation-invariance tests proving ZERO lookahead bias in indicators and causal strategy scores."""

import numpy as np
import pandas as pd

from crypto_oracle.analytics.backtest import compute_causal_scores, merge_causal_features
from crypto_oracle.analytics.indicators import compute_indicators


def _synthetic_history(n: int = 420) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    rng = np.random.default_rng(123)
    dates = pd.date_range("2023-01-01", periods=n, freq="D").strftime("%Y-%m-%d")
    close = 20000.0 * np.exp(np.cumsum(rng.normal(0.0012, 0.028, size=n)))
    ohlcv = pd.DataFrame(
        {
            "date": dates,
            "open": close * (1.0 + rng.normal(0.0, 0.005, size=n)),
            "high": close * 1.025,
            "low": close * 0.975,
            "close": close,
            "volume": rng.uniform(5e8, 3e9, size=n),
        }
    )
    fng = pd.DataFrame({"date": dates[::2], "fng_value": rng.integers(10, 90, size=len(dates[::2]))})
    macro = {"vix": pd.DataFrame({"date": dates[::3], "close": rng.uniform(12, 42, size=len(dates[::3]))})}
    return ohlcv, fng, macro


def test_truncation_invariance_zero_lookahead():
    ohlcv, fng, macro = _synthetic_history(420)
    cut = 300
    cut_date = ohlcv["date"].iloc[cut - 1]

    # Full run
    full_ind = compute_indicators(ohlcv)
    full_merged = merge_causal_features(full_ind, fng, macro)
    full_scored = compute_causal_scores(full_merged)

    # Truncated run with future data completely removed
    trunc_ohlcv = ohlcv.iloc[:cut].copy()
    trunc_fng = fng[fng["date"] <= cut_date].copy()
    trunc_macro = {k: v[v["date"] <= cut_date].copy() for k, v in macro.items()}

    trunc_ind = compute_indicators(trunc_ohlcv)
    trunc_merged = merge_causal_features(trunc_ind, trunc_fng, trunc_macro)
    trunc_scored = compute_causal_scores(trunc_merged)

    cols = ["ema_20", "sma_50", "sma_200", "mayer_multiple", "rsi_14", "macd_hist", "atr_14", "fng_value", "short_score", "long_score"]
    for col in cols:
        pd.testing.assert_series_equal(
            full_scored[col].iloc[:cut].reset_index(drop=True),
            trunc_scored[col].reset_index(drop=True),
            check_exact=False,
            rtol=1e-10,
            atol=1e-10,
        )
