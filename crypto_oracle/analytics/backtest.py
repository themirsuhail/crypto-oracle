"""Strict no-lookahead walk-forward backtester (Short-Term & Long-Term >= 365d) + Oracle benchmark."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from crypto_oracle.config import DEFAULT_FEE_PCT, DEFAULT_SLIPPAGE_PCT, MIN_LONG_HOLD_DAYS
from crypto_oracle.models import BacktestMetrics, BacktestTrade, OracleTrade


def merge_causal_features(
    df_ind: pd.DataFrame,
    fng_df: pd.DataFrame,
    macro_bundle: Dict[str, pd.DataFrame],
) -> pd.DataFrame:
    """Left-join Fear & Greed and macro series causally using forward-fill only (never bfill!)."""
    out = df_ind.copy().sort_values("date").reset_index(drop=True)

    if fng_df is not None and not fng_df.empty:
        f = fng_df[["date", "fng_value"]].drop_duplicates(subset=["date"], keep="last").copy()
        f["fng_value"] = pd.to_numeric(f["fng_value"], errors="coerce")
        out = out.merge(f, on="date", how="left")
        out["fng_value"] = out["fng_value"].ffill()
    else:
        out["fng_value"] = np.nan

    for key in ("vix", "dxy", "oil"):
        mdf = macro_bundle.get(key) if macro_bundle else None
        if mdf is not None and not mdf.empty:
            m = mdf[["date", "close"]].drop_duplicates(subset=["date"], keep="last").rename(columns={"close": f"macro_{key}"})
            m[f"macro_{key}"] = pd.to_numeric(m[f"macro_{key}"], errors="coerce")
            out = out.merge(m, on="date", how="left")
            out[f"macro_{key}"] = out[f"macro_{key}"].ffill()
        else:
            out[f"macro_{key}"] = np.nan

    return out


def compute_causal_scores(df: pd.DataFrame) -> pd.DataFrame:
    """Compute strictly causal Short-Term and Long-Term entry/exit scores in [-100, +100].

    Truncation invariance guarantee: score[t] depends ONLY on rows 0..t.
    """
    out = df.copy()

    rsi = out["rsi_14"]
    macd_hist = out["macd_hist"]
    macd_hist_prev = macd_hist.shift(1)
    bb_pct = out["bb_pct_b"]
    mayer = out["mayer_multiple"]
    close = out["close"]
    sma50 = out["sma_50"]
    sma200 = out["sma_200"]
    dd_ath = out["dd_ath_pct"]
    dd_365 = out["dd_365d_pct"]
    ret30 = out["ret_30d"]
    fng = out["fng_value"]
    vix = out["macro_vix"]

    # --- Short-Term Tactical Score (-100..+100) ---
    st = pd.Series(0.0, index=out.index)
    # RSI mean-reversion / oversold-to-overbought
    st += np.where(rsi < 30, 32.0, np.where(rsi < 40, 18.0, np.where(rsi > 75, -34.0, np.where(rsi > 65, -18.0, 0.0))))
    # Bollinger Band extremes
    st += np.where(bb_pct < 0.08, 22.0, np.where(bb_pct < 0.25, 11.0, np.where(bb_pct > 0.95, -22.0, np.where(bb_pct > 0.80, -10.0, 0.0))))
    # MACD histogram inflection (causal: compares t vs t-1)
    st += np.where((macd_hist > macd_hist_prev) & (macd_hist < 0), 16.0, 0.0)
    st += np.where((macd_hist > macd_hist_prev) & (macd_hist >= 0), 10.0, 0.0)
    st += np.where((macd_hist < macd_hist_prev) & (macd_hist > 0), -14.0, 0.0)
    st += np.where((macd_hist < macd_hist_prev) & (macd_hist <= 0), -8.0, 0.0)
    # Trend context (pullbacks inside uptrend score higher)
    st += np.where(sma200.notna() & (close > sma200), 10.0, -6.0)
    st += np.where(sma50.notna() & (close < sma50 * 0.94) & sma200.notna() & (close > sma200 * 0.92), 14.0, 0.0)
    # Fear & Greed contrarian boost (when available)
    st += np.where(fng.notna() & (fng <= 22), 18.0, np.where(fng.notna() & (fng <= 35), 9.0, 0.0))
    st += np.where(fng.notna() & (fng >= 80), -20.0, np.where(fng.notna() & (fng >= 68), -10.0, 0.0))
    # Severe macro panic slight dip penalty / wait signal
    st += np.where(vix.notna() & (vix >= 35), -8.0, 0.0)
    # Overextended short-term chase penalty
    st += np.where(ret30.notna() & (ret30 > 0.35), -14.0, np.where(ret30.notna() & (ret30 < -0.22), 12.0, 0.0))

    out["short_score"] = st.clip(-100.0, 100.0)

    # --- Long-Term Cycle / Value Score (-100..+100) ---
    lt = pd.Series(0.0, index=out.index)
    # Mayer Multiple (Close / SMA200) — historically one of crypto's strongest cycle gauges
    lt += np.where(
        mayer.notna() & (mayer <= 0.72),
        38.0,
        np.where(
            mayer.notna() & (mayer <= 0.88),
            26.0,
            np.where(
                mayer.notna() & (mayer <= 1.05),
                12.0,
                np.where(
                    mayer.notna() & (mayer >= 2.2),
                    -40.0,
                    np.where(mayer.notna() & (mayer >= 1.65), -24.0, np.where(mayer.notna() & (mayer >= 1.35), -10.0, 0.0)),
                ),
            ),
        ),
    )
    # Deep drawdown from ATH favors 1+ year accumulation; near ATH favors caution
    lt += np.where(
        dd_ath.notna() & (dd_ath <= -65),
        26.0,
        np.where(dd_ath.notna() & (dd_ath <= -45), 18.0, np.where(dd_ath.notna() & (dd_ath <= -25), 8.0, np.where(dd_ath.notna() & (dd_ath > -5), -12.0, 0.0))),
    )
    # Rolling 365d drawdown value confirmation
    lt += np.where(dd_365.notna() & (dd_365 <= -40), 14.0, np.where(dd_365.notna() & (dd_365 <= -20), 6.0, 0.0))
    # RSI cycle washout vs euphoria
    lt += np.where(rsi < 35, 16.0, np.where(rsi < 45, 7.0, np.where(rsi > 76, -22.0, np.where(rsi > 68, -10.0, 0.0))))
    # Historical Fear & Greed cycle filter
    lt += np.where(fng.notna() & (fng <= 25), 20.0, np.where(fng.notna() & (fng <= 40), 10.0, np.where(fng.notna() & (fng >= 78), -22.0, np.where(fng.notna() & (fng >= 65), -10.0, 0.0))))

    out["long_score"] = lt.clip(-100.0, 100.0)
    return out


def _compute_metrics(
    strategy_name: str,
    period_label: str,
    df_slice: pd.DataFrame,
    equity_curve: pd.Series,
    trades: List[BacktestTrade],
    days_in_market: int,
    roundtrip_cost_pct: float,
) -> BacktestMetrics:
    start_date = str(df_slice["date"].iloc[0])
    end_date = str(df_slice["date"].iloc[-1])
    days = max(1, len(df_slice))
    years = max(days / 365.0, 1.0 / 365.0)

    eq = equity_curve.values.astype(float)
    total_ret = ((eq[-1] / eq[0]) - 1.0) * 100.0 if eq[0] > 0 else 0.0
    cagr = ((eq[-1] / eq[0]) ** (1.0 / years) - 1.0) * 100.0 if eq[0] > 0 and eq[-1] > 0 else -100.0

    # Max drawdown
    peaks = np.maximum.accumulate(eq)
    dd = (eq / np.where(peaks > 0, peaks, 1.0) - 1.0) * 100.0
    max_dd = float(np.min(dd)) if len(dd) else 0.0

    # Buy & Hold comparison
    px = df_slice["close"].values.astype(float)
    bh_ret = ((px[-1] / px[0]) - 1.0) * 100.0 if px[0] > 0 else 0.0
    bh_peaks = np.maximum.accumulate(px)
    bh_dd = float(np.min((px / np.where(bh_peaks > 0, bh_peaks, 1.0) - 1.0) * 100.0)) if len(px) else 0.0

    # Daily Sharpe & Sortino (crypto 365d calendar, rf=0)
    daily_rets = np.diff(eq) / np.where(eq[:-1] > 0, eq[:-1], 1.0)
    std = float(np.std(daily_rets, ddof=1)) if len(daily_rets) > 2 else 0.0
    mean_r = float(np.mean(daily_rets)) if len(daily_rets) > 0 else 0.0
    sharpe = (mean_r / std) * np.sqrt(365.0) if std > 1e-10 else 0.0
    downside = daily_rets[daily_rets < 0]
    down_std = float(np.std(downside, ddof=1)) if len(downside) > 2 else 0.0
    sortino = (mean_r / down_std) * np.sqrt(365.0) if down_std > 1e-10 else sharpe

    closed = [t for t in trades if not t.is_open]
    wins = [t for t in closed if t.net_return_pct > 0]
    losses = [t for t in closed if t.net_return_pct <= 0]
    win_rate = (len(wins) / len(closed) * 100.0) if closed else 0.0
    gross_win = sum(t.net_return_pct for t in wins)
    gross_loss = abs(sum(t.net_return_pct for t in losses))
    profit_factor = round(gross_win / gross_loss, 2) if gross_loss > 1e-9 else (None if not wins else 99.9)
    avg_trade = float(np.mean([t.net_return_pct for t in closed])) if closed else 0.0
    avg_hold = float(np.mean([t.hold_days for t in closed])) if closed else 0.0

    return BacktestMetrics(
        strategy_name=strategy_name,
        period_label=period_label,
        start_date=start_date,
        end_date=end_date,
        days=days,
        total_trades=len(closed),
        winning_trades=len(wins),
        losing_trades=len(losses),
        win_rate_pct=round(win_rate, 1),
        total_return_pct=round(total_ret, 2),
        cagr_pct=round(max(-99.9, min(999.0, cagr)), 2),
        buy_and_hold_return_pct=round(bh_ret, 2),
        alpha_vs_bh_pct=round(total_ret - bh_ret, 2),
        max_drawdown_pct=round(max_dd, 2),
        buy_and_hold_max_drawdown_pct=round(bh_dd, 2),
        sharpe_ratio=round(sharpe, 2),
        sortino_ratio=round(sortino, 2),
        profit_factor=profit_factor,
        avg_trade_return_pct=round(avg_trade, 2),
        avg_hold_days=round(avg_hold, 1),
        time_in_market_pct=round((days_in_market / days) * 100.0, 1),
        fee_slippage_roundtrip_pct=round(roundtrip_cost_pct, 2),
    )


def _simulate_strategy(
    df: pd.DataFrame,
    mode: str,
    fee_pct: float = DEFAULT_FEE_PCT,
    slippage_pct: float = DEFAULT_SLIPPAGE_PCT,
    fx_rate: float = 1.0,
) -> Tuple[List[BacktestTrade], pd.Series, int]:
    """Run strictly causal next-day-open execution backtest."""
    cost_side = (fee_pct + slippage_pct) / 100.0
    n = len(df)
    equity = np.ones(n, dtype=float)
    trades: List[BacktestTrade] = []

    if n < 30:
        return trades, pd.Series(equity, index=df.index), 0

    in_pos = False
    entry_idx = -1
    entry_px_raw = 0.0
    entry_px_eff = 0.0
    entry_score = 0.0
    peak_px = 0.0
    stop_px = 0.0
    target_px = 0.0
    cash = 1.0
    units = 0.0
    days_in_market = 0

    score_col = "short_score" if mode == "short" else "long_score"
    opens = df["open"].values
    closes = df["close"].values
    highs = df["high"].values
    lows = df["low"].values
    dates = df["date"].values
    scores = df[score_col].values
    atrs = df["atr_14"].values
    mayers = df["mayer_multiple"].values
    rsis = df["rsi_14"].values
    fngs = df["fng_value"].values

    for i in range(1, n):
        prev = i - 1
        # Mark-to-market equity at bar close i
        if in_pos:
            days_in_market += 1
            exit_signal = False
            exit_reason = ""
            exec_px = float(opens[i])
            hold_days = i - entry_idx

            if mode == "short":
                # Check intraday stop-loss or take-profit conservatively
                if lows[i] <= stop_px:
                    exec_px = min(float(opens[i]), stop_px)
                    exit_signal = True
                    exit_reason = "Stop-Loss Hit"
                elif highs[i] >= target_px:
                    exec_px = max(float(opens[i]), target_px)
                    exit_signal = True
                    exit_reason = "ATR Target Reached"
                elif hold_days >= 5 and scores[prev] <= -32:
                    exit_signal = True
                    exit_reason = "Overbought / Bearish Signal"
                elif hold_days >= 60:
                    exit_signal = True
                    exit_reason = "Max Hold (60d)"
                else:
                    # Trail stop upward once trade gains momentum
                    atr_prev = float(atrs[prev]) if pd.notna(atrs[prev]) else closes[prev] * 0.04
                    peak_px = max(peak_px, float(closes[prev]))
                    if peak_px > entry_px_raw * 1.06:
                        stop_px = max(stop_px, peak_px - 2.6 * atr_prev)
            else:
                # Long-duration cycle strategy: strictly respect >= 365d hold before discretionary exit
                if hold_days >= MIN_LONG_HOLD_DAYS:
                    m_prev = mayers[prev]
                    r_prev = rsis[prev]
                    f_prev = fngs[prev]
                    if pd.notna(m_prev) and m_prev >= 2.05:
                        exit_signal = True
                        exit_reason = "Cycle Overheat (Mayer >= 2.05)"
                    elif scores[prev] <= -30:
                        exit_signal = True
                        exit_reason = "Long-Term Euphoria Exit"
                    elif pd.notna(r_prev) and r_prev >= 78 and pd.notna(f_prev) and f_prev >= 78:
                        exit_signal = True
                        exit_reason = "Extreme Greed + RSI Exhaustion"
                    elif hold_days >= 760:
                        exit_signal = True
                        exit_reason = "Cycle Time Exit (~2.1y)"

            if exit_signal:
                eff_exit = exec_px * (1.0 - cost_side)
                cash = units * eff_exit
                gross_ret = ((exec_px / entry_px_raw) - 1.0) * 100.0
                net_ret = ((eff_exit / entry_px_eff) - 1.0) * 100.0
                trades.append(
                    BacktestTrade(
                        entry_date=str(dates[entry_idx]),
                        entry_price=round(entry_px_raw * fx_rate, 6),
                        exit_date=str(dates[i]),
                        exit_price=round(exec_px * fx_rate, 6),
                        hold_days=int(hold_days),
                        gross_return_pct=round(gross_ret, 2),
                        net_return_pct=round(net_ret, 2),
                        exit_reason=exit_reason,
                        entry_score=round(float(entry_score), 1),
                    )
                )
                in_pos = False
                units = 0.0
                equity[i] = cash
                continue

            equity[i] = units * float(closes[i])
        else:
            # Causal entry evaluated strictly on prev bar (i-1), executed at bar i Open
            enter_thresh = 30.0 if mode == "short" else 26.0
            warm_bar = 55 if mode == "short" else 200
            if prev >= warm_bar and scores[prev] >= enter_thresh:
                raw_entry = float(opens[i])
                eff_entry = raw_entry * (1.0 + cost_side)
                units = cash / eff_entry
                cash = 0.0
                in_pos = True
                entry_idx = i
                entry_px_raw = raw_entry
                entry_px_eff = eff_entry
                entry_score = float(scores[prev])
                peak_px = raw_entry
                atr_prev = float(atrs[prev]) if pd.notna(atrs[prev]) else raw_entry * 0.04
                if mode == "short":
                    stop_px = raw_entry - max(2.0 * atr_prev, raw_entry * 0.055)
                    target_px = raw_entry + max(3.6 * atr_prev, raw_entry * 0.12)
                equity[i] = units * float(closes[i])
            else:
                equity[i] = cash

    # Record open trade at end of sample (clearly flagged as open)
    if in_pos:
        cur_px = float(closes[-1])
        eff_cur = cur_px * (1.0 - cost_side)
        trades.append(
            BacktestTrade(
                entry_date=str(dates[entry_idx]),
                entry_price=round(entry_px_raw * fx_rate, 6),
                exit_date=str(dates[-1]),
                exit_price=round(cur_px * fx_rate, 6),
                hold_days=int((n - 1) - entry_idx),
                gross_return_pct=round(((cur_px / entry_px_raw) - 1.0) * 100.0, 2),
                net_return_pct=round(((eff_cur / entry_px_eff) - 1.0) * 100.0, 2),
                exit_reason="Open Position",
                entry_score=round(float(entry_score), 1),
                is_open=True,
            )
        )

    return trades, pd.Series(equity, index=df.index), days_in_market


def compute_oracle_benchmarks(df: pd.DataFrame, fx_rate: float = 1.0) -> Dict[str, List[OracleTrade]]:
    """Compute theoretical hindsight-optimal trades (clearly separated as non-tradeable ceiling)."""
    if len(df) < 60:
        return {"short_term": [], "long_term": []}

    dates = df["date"].values
    closes = df["close"].values.astype(float)

    def zigzag_trades(min_swing_pct: float, min_days: int) -> List[OracleTrade]:
        out: List[OracleTrade] = []
        n = len(closes)
        i = 0
        state = "seek_low"
        low_idx = 0
        high_idx = 0
        while i < n:
            if state == "seek_low":
                if closes[i] <= closes[low_idx]:
                    low_idx = i
                elif (closes[i] / closes[low_idx] - 1.0) * 100.0 >= min_swing_pct and (i - low_idx) >= min_days:
                    state = "seek_high"
                    high_idx = i
            else:
                if closes[i] >= closes[high_idx]:
                    high_idx = i
                elif (closes[i] / closes[high_idx] - 1.0) * 100.0 <= -min_swing_pct * 0.6:
                    hold = high_idx - low_idx
                    if hold >= min_days:
                        out.append(
                            OracleTrade(
                                entry_date=str(dates[low_idx]),
                                entry_price=round(closes[low_idx] * fx_rate, 6),
                                exit_date=str(dates[high_idx]),
                                exit_price=round(closes[high_idx] * fx_rate, 6),
                                hold_days=int(hold),
                                return_pct=round((closes[high_idx] / closes[low_idx] - 1.0) * 100.0, 2),
                            )
                        )
                    state = "seek_low"
                    low_idx = i
            i += 1
        if state == "seek_high" and (high_idx - low_idx) >= min_days:
            out.append(
                OracleTrade(
                    entry_date=str(dates[low_idx]),
                    entry_price=round(closes[low_idx] * fx_rate, 6),
                    exit_date=str(dates[high_idx]),
                    exit_price=round(closes[high_idx] * fx_rate, 6),
                    hold_days=int(high_idx - low_idx),
                    return_pct=round((closes[high_idx] / closes[low_idx] - 1.0) * 100.0, 2),
                )
            )
        return out

    short_oracle = zigzag_trades(min_swing_pct=22.0, min_days=14)
    long_oracle = zigzag_trades(min_swing_pct=55.0, min_days=MIN_LONG_HOLD_DAYS)
    return {
        "short_term": short_oracle[-10:],
        "long_term": long_oracle[-6:],
    }


def _build_split_result(
    df_scored: pd.DataFrame,
    mode: str,
    label: str,
    fee_pct: float,
    slippage_pct: float,
    fx_rate: float,
) -> Dict[str, Any]:
    roundtrip = 2.0 * (fee_pct + slippage_pct)
    trades_full, eq_full, dim_full = _simulate_strategy(df_scored, mode, fee_pct, slippage_pct, fx_rate)
    full_metrics = _compute_metrics(label, "Full History", df_scored, eq_full, trades_full, dim_full, roundtrip)

    # Strict chronological 70% In-Sample / 30% Out-of-Sample validation
    split_idx = int(len(df_scored) * 0.70)
    is_df = df_scored.iloc[:split_idx].reset_index(drop=True)
    oos_df = df_scored.iloc[split_idx:].reset_index(drop=True)

    is_trades, is_eq, is_dim = _simulate_strategy(is_df, mode, fee_pct, slippage_pct, fx_rate)
    oos_trades, oos_eq, oos_dim = _simulate_strategy(oos_df, mode, fee_pct, slippage_pct, fx_rate)

    is_metrics = _compute_metrics(label, "In-Sample (70%)", is_df, is_eq, is_trades, is_dim, roundtrip)
    oos_metrics = _compute_metrics(label, "Out-of-Sample (30%)", oos_df, oos_eq, oos_trades, oos_dim, roundtrip)

    # Compact equity curve for plotting (downsample nicely <= 320 points)
    step = max(1, len(df_scored) // 300)
    bh_norm = (df_scored["close"].values / max(df_scored["close"].values[0], 1e-9)) * 100.0
    eq_norm = (eq_full.values / max(eq_full.values[0], 1e-9)) * 100.0
    curve = []
    for i in range(0, len(df_scored), step):
        curve.append(
            {
                "date": str(df_scored["date"].iloc[i]),
                "strategy": round(float(eq_norm[i]), 2),
                "buy_hold": round(float(bh_norm[i]), 2),
            }
        )
    if curve and curve[-1]["date"] != str(df_scored["date"].iloc[-1]):
        curve.append(
            {
                "date": str(df_scored["date"].iloc[-1]),
                "strategy": round(float(eq_norm[-1]), 2),
                "buy_hold": round(float(bh_norm[-1]), 2),
            }
        )

    return {
        "full": full_metrics.model_dump(),
        "in_sample": is_metrics.model_dump(),
        "out_of_sample": oos_metrics.model_dump(),
        "trades": [t.model_dump() for t in trades_full[-35:]],
        "equity_curve": curve,
    }


def run_backtests(
    df_ind: pd.DataFrame,
    fng_df: pd.DataFrame,
    macro_bundle: Dict[str, pd.DataFrame],
    fee_pct: float = DEFAULT_FEE_PCT,
    slippage_pct: float = DEFAULT_SLIPPAGE_PCT,
    fx_rate: float = 1.0,
) -> Tuple[pd.DataFrame, Dict[str, Any], Dict[str, List[OracleTrade]]]:
    """Run causal scoring, walk-forward backtests (short + long >=365d), and oracle ceiling benchmarks."""
    merged = merge_causal_features(df_ind, fng_df, macro_bundle)
    scored = compute_causal_scores(merged)

    backtests = {
        "short_term": _build_split_result(scored, "short", "Tactical Swing (Short-Term)", fee_pct, slippage_pct, fx_rate),
        "long_term": _build_split_result(scored, "long", "Cycle Position (1+ Year)", fee_pct, slippage_pct, fx_rate),
    }
    oracles = compute_oracle_benchmarks(scored, fx_rate=fx_rate)
    return scored, backtests, oracles
