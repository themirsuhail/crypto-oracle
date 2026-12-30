"""Strict causal technical indicators, support/resistance clustering, and cycle phase analysis."""

from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from crypto_oracle.config import BTC_HALVING_DATES


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Compute strictly causal daily technical indicators (no lookahead bias)."""
    out = df.copy().sort_values("date").reset_index(drop=True)
    for col in ("open", "high", "low", "close", "volume"):
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out.dropna(subset=["close"]).reset_index(drop=True)

    close = out["close"]
    high = out["high"]
    low = out["low"]
    volume = out["volume"].fillna(0.0)

    # Moving averages
    out["ema_20"] = close.ewm(span=20, adjust=False, min_periods=20).mean()
    out["sma_50"] = close.rolling(50, min_periods=50).mean()
    out["sma_200"] = close.rolling(200, min_periods=200).mean()
    out["mayer_multiple"] = close / out["sma_200"]

    # Returns (multi-horizon backward-looking)
    out["ret_1d"] = close.pct_change(1)
    out["ret_7d"] = close.pct_change(7)
    out["ret_30d"] = close.pct_change(30)
    out["ret_90d"] = close.pct_change(90)
    out["ret_180d"] = close.pct_change(180)
    out["ret_365d"] = close.pct_change(365)

    # Wilder's RSI(14)
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / 14.0, adjust=False, min_periods=14).mean()
    avg_loss = loss.ewm(alpha=1.0 / 14.0, adjust=False, min_periods=14).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    # Handle edge cases: zero loss -> 100, zero gain & loss -> 50
    rsi = np.where((avg_loss == 0) & (avg_gain > 0), 100.0, rsi)
    rsi = np.where((avg_loss == 0) & (avg_gain == 0), 50.0, rsi)
    out["rsi_14"] = pd.Series(rsi, index=out.index)
    out.loc[out.index < 14, "rsi_14"] = np.nan

    # MACD (12, 26, 9)
    ema_12 = close.ewm(span=12, adjust=False, min_periods=12).mean()
    ema_26 = close.ewm(span=26, adjust=False, min_periods=26).mean()
    out["macd"] = ema_12 - ema_26
    out["macd_signal"] = out["macd"].ewm(span=9, adjust=False, min_periods=9).mean()
    out["macd_hist"] = out["macd"] - out["macd_signal"]

    # Bollinger Bands (20, 2)
    bb_mid = close.rolling(20, min_periods=20).mean()
    bb_std = close.rolling(20, min_periods=20).std(ddof=0)
    out["bb_mid"] = bb_mid
    out["bb_upper"] = bb_mid + 2.0 * bb_std
    out["bb_lower"] = bb_mid - 2.0 * bb_std
    band_width = (out["bb_upper"] - out["bb_lower"]).replace(0.0, np.nan)
    out["bb_pct_b"] = (close - out["bb_lower"]) / band_width
    out["bb_width_pct"] = (band_width / bb_mid.replace(0.0, np.nan)) * 100.0

    # Wilder's ATR(14)
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    out["atr_14"] = tr.ewm(alpha=1.0 / 14.0, adjust=False, min_periods=14).mean()
    out["atr_pct"] = (out["atr_14"] / close.replace(0.0, np.nan)) * 100.0

    # ADX(14) trend strength
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    atr_safe = out["atr_14"].replace(0.0, np.nan)
    plus_di = 100.0 * pd.Series(plus_dm, index=out.index).ewm(alpha=1.0 / 14.0, adjust=False, min_periods=14).mean() / atr_safe
    minus_di = 100.0 * pd.Series(minus_dm, index=out.index).ewm(alpha=1.0 / 14.0, adjust=False, min_periods=14).mean() / atr_safe
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)
    out["plus_di"] = plus_di
    out["minus_di"] = minus_di
    out["adx_14"] = dx.ewm(alpha=1.0 / 14.0, adjust=False, min_periods=14).mean()

    # Volatility (annualized using crypto 365-day calendar)
    log_ret = np.log(close / close.shift(1))
    out["vol_30d"] = log_ret.rolling(30, min_periods=20).std() * np.sqrt(365.0) * 100.0
    out["vol_90d"] = log_ret.rolling(90, min_periods=45).std() * np.sqrt(365.0) * 100.0

    # Drawdown from expanding ATH & rolling 365d high
    out["ath_running"] = close.cummax()
    out["dd_ath_pct"] = ((close / out["ath_running"]) - 1.0) * 100.0
    high_365 = close.rolling(365, min_periods=30).max()
    out["dd_365d_pct"] = ((close / high_365) - 1.0) * 100.0
    low_365 = close.rolling(365, min_periods=30).min()
    out["pos_365d_pct"] = ((close - low_365) / (high_365 - low_365).replace(0.0, np.nan)) * 100.0

    # Volume z-score & OBV
    vol_mean = volume.rolling(30, min_periods=15).mean()
    vol_std = volume.rolling(30, min_periods=15).std().replace(0.0, np.nan)
    out["volume_z30"] = (volume - vol_mean) / vol_std
    direction = np.sign(close.diff().fillna(0.0))
    out["obv"] = (direction * volume).cumsum()

    return out


def compute_support_resistance(df: pd.DataFrame, lookback: int = 240, current_price: Optional[float] = None) -> Dict[str, Any]:
    """Identify key price support and resistance levels using swing pivots and clustering."""
    tail = df.tail(lookback).copy().reset_index(drop=True)
    if len(tail) < 20:
        px = current_price or float(tail["close"].iloc[-1])
        return {"supports": [px * 0.94, px * 0.88], "resistances": [px * 1.08, px * 1.18]}

    px = float(current_price or tail["close"].iloc[-1])
    highs = tail["high"].values
    lows = tail["low"].values
    pivots: List[float] = []
    win = 5
    for i in range(win, len(tail) - win):
        if lows[i] == np.min(lows[i - win : i + win + 1]):
            pivots.append(float(lows[i]))
        if highs[i] == np.max(highs[i - win : i + win + 1]):
            pivots.append(float(highs[i]))

    # Include recent key range extremes and moving averages as structural levels
    pivots.append(float(tail["low"].tail(30).min()))
    pivots.append(float(tail["high"].tail(30).max()))
    for col in ("sma_50", "sma_200"):
        if col in tail.columns and pd.notna(tail[col].iloc[-1]):
            pivots.append(float(tail[col].iloc[-1]))

    # Cluster nearby price levels within 3.5%
    pivots.sort()
    clusters: List[List[float]] = []
    for p in pivots:
        if not clusters or (p - np.mean(clusters[-1])) / max(np.mean(clusters[-1]), 1e-9) > 0.035:
            clusters.append([p])
        else:
            clusters[-1].append(p)

    levels = [
        {"price": float(np.mean(c)), "touches": len(c)}
        for c in clusters
        if np.mean(c) > 0
    ]

    supports = sorted(
        [lv for lv in levels if lv["price"] < px * 0.992],
        key=lambda x: x["price"],
        reverse=True,
    )
    resistances = sorted(
        [lv for lv in levels if lv["price"] > px * 1.008],
        key=lambda x: x["price"],
    )

    sup_prices = [round(lv["price"], 6) for lv in supports[:3]]
    res_prices = [round(lv["price"], 6) for lv in resistances[:3]]

    # Sensible ATR-aware fallback if asset is at all-time high or low
    atr = float(tail["atr_14"].iloc[-1]) if "atr_14" in tail.columns and pd.notna(tail["atr_14"].iloc[-1]) else px * 0.04
    while len(sup_prices) < 2:
        sup_prices.append(round(max(px * 0.01, px - (len(sup_prices) + 1) * 2.2 * atr), 6))
    while len(res_prices) < 2:
        res_prices.append(round(px + (len(res_prices) + 1) * 2.6 * atr, 6))

    return {
        "supports": sup_prices,
        "resistances": res_prices,
        "support_levels": supports[:4],
        "resistance_levels": resistances[:4],
    }


def compute_cycle_context(latest_date_str: str) -> Dict[str, Any]:
    """Compute Bitcoin halving cycle phase for broader crypto market cycle framing."""
    today = dt.date.fromisoformat(latest_date_str)
    halvings = [dt.date.fromisoformat(d) for d in BTC_HALVING_DATES]
    past = [d for d in halvings if d <= today]
    future = [d for d in halvings if d > today]

    if not past:
        return {"phase": "Pre-Halving", "days_since_halving": None, "days_to_next_halving": None}

    last_h = past[-1]
    next_h = future[0] if future else None
    days_since = (today - last_h).days
    days_to_next = (next_h - today).days if next_h else None
    total_cycle = (next_h - last_h).days if next_h else 1460
    progress_pct = round(min(100.0, max(0.0, (days_since / total_cycle) * 100.0)), 1)

    if days_since < 180:
        phase = "Post-Halving Re-Accumulation"
        bias = "Constructive"
    elif days_since < 550:
        phase = "Mid-Cycle Expansion Window"
        bias = "Bullish (Watch Euphoria)"
    elif days_since < 900:
        phase = "Late-Cycle Distribution / Cool-Down"
        bias = "Cautious"
    else:
        phase = "Bear / Cycle-Bottom Accumulation"
        bias = "Long-Term Value Zone"

    return {
        "last_halving_date": last_h.isoformat(),
        "next_halving_est": next_h.isoformat() if next_h else None,
        "days_since_halving": days_since,
        "days_to_next_halving": days_to_next,
        "cycle_progress_pct": progress_pct,
        "phase": phase,
        "historical_bias": bias,
    }


def _safe_float(val: Any, digits: int = 2) -> Optional[float]:
    if val is None or (isinstance(val, float) and (np.isnan(val) or np.isinf(val))):
        return None
    try:
        fv = float(val)
        if np.isnan(fv) or np.isinf(fv):
            return None
        return round(fv, digits)
    except Exception:
        return None


def build_technical_snapshot(df_ind: pd.DataFrame, fx_rate: float = 1.0) -> Dict[str, Any]:
    """Summarize the latest causal indicator readings plus key structural levels."""
    last = df_ind.iloc[-1]
    prev = df_ind.iloc[-2] if len(df_ind) > 1 else last
    px = float(last["close"])
    sr = compute_support_resistance(df_ind, current_price=px)

    sma50 = _safe_float(last.get("sma_50"), 6)
    sma200 = _safe_float(last.get("sma_200"), 6)
    if sma50 and sma200:
        trend = "Bullish (Golden Cross)" if sma50 > sma200 else "Bearish (Death Cross)"
    elif sma200:
        trend = "Above 200D SMA" if px > sma200 else "Below 200D SMA"
    else:
        trend = "Insufficient history (<200d)"

    return {
        "date": str(last["date"]),
        "close": round(px * fx_rate, 6),
        "ema_20": round(float(last["ema_20"]) * fx_rate, 6) if pd.notna(last.get("ema_20")) else None,
        "sma_50": round(sma50 * fx_rate, 6) if sma50 else None,
        "sma_200": round(sma200 * fx_rate, 6) if sma200 else None,
        "mayer_multiple": _safe_float(last.get("mayer_multiple"), 3),
        "rsi_14": _safe_float(last.get("rsi_14"), 2),
        "rsi_prev": _safe_float(prev.get("rsi_14"), 2),
        "macd": _safe_float(last.get("macd"), 4),
        "macd_signal": _safe_float(last.get("macd_signal"), 4),
        "macd_hist": _safe_float(last.get("macd_hist"), 4),
        "macd_hist_prev": _safe_float(prev.get("macd_hist"), 4),
        "bb_upper": round(float(last["bb_upper"]) * fx_rate, 6) if pd.notna(last.get("bb_upper")) else None,
        "bb_mid": round(float(last["bb_mid"]) * fx_rate, 6) if pd.notna(last.get("bb_mid")) else None,
        "bb_lower": round(float(last["bb_lower"]) * fx_rate, 6) if pd.notna(last.get("bb_lower")) else None,
        "bb_pct_b": _safe_float(last.get("bb_pct_b"), 3),
        "bb_width_pct": _safe_float(last.get("bb_width_pct"), 2),
        "atr_14": round(float(last["atr_14"]) * fx_rate, 6) if pd.notna(last.get("atr_14")) else None,
        "atr_pct": _safe_float(last.get("atr_pct"), 2),
        "adx_14": _safe_float(last.get("adx_14"), 2),
        "vol_30d_pct": _safe_float(last.get("vol_30d"), 2),
        "vol_90d_pct": _safe_float(last.get("vol_90d"), 2),
        "dd_ath_pct": _safe_float(last.get("dd_ath_pct"), 2),
        "dd_365d_pct": _safe_float(last.get("dd_365d_pct"), 2),
        "pos_365d_pct": _safe_float(last.get("pos_365d_pct"), 1),
        "volume_z30": _safe_float(last.get("volume_z30"), 2),
        "trend_regime": trend,
        "supports": [round(s * fx_rate, 6) for s in sr["supports"]],
        "resistances": [round(r * fx_rate, 6) for r in sr["resistances"]],
    }
