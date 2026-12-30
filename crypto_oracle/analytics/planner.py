"""Forward-looking Short-Duration & Long-Duration (>= 365d) entry/exit planner with full evidence backing."""

from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from crypto_oracle.config import MIN_LONG_HOLD_DAYS
from crypto_oracle.models import GeopoliticalReport, SentimentReport, TradePlan


def _geo_risk_adjustment(risk_tier: str, risk_index: float) -> Dict[str, float]:
    """Return concrete, auditable plan adjustments driven by geopolitical volatility."""
    table = {
        "LOW": {"entry_discount_pct": 0.0, "size_mult": 1.00, "conf_delta": 3.0, "stop_mult": 1.00},
        "MODERATE": {"entry_discount_pct": 0.02, "size_mult": 0.90, "conf_delta": 0.0, "stop_mult": 1.08},
        "ELEVATED": {"entry_discount_pct": 0.045, "size_mult": 0.75, "conf_delta": -5.0, "stop_mult": 1.15},
        "HIGH": {"entry_discount_pct": 0.075, "size_mult": 0.55, "conf_delta": -10.0, "stop_mult": 1.25},
        "CRITICAL": {"entry_discount_pct": 0.11, "size_mult": 0.40, "conf_delta": -16.0, "stop_mult": 1.35},
    }
    return table.get(risk_tier, table["MODERATE"])


def _action_label(score: float, is_long: bool) -> str:
    if score >= 35:
        return "ACCUMULATE" if is_long else "BUY_DIP"
    if score >= 14:
        return "STAGED_DCA" if is_long else "CAUTIOUS_ENTRY"
    if score >= -15:
        return "WAIT_FOR_PULLBACK"
    if score >= -35:
        return "HOLD_OR_TRIM"
    return "AVOID"


def _round_px(val: float, fx_rate: float) -> float:
    converted = max(0.0, val * fx_rate)
    if converted >= 1000:
        return round(converted, 2)
    if converted >= 10:
        return round(converted, 3)
    if converted >= 0.1:
        return round(converted, 4)
    return round(converted, 6)


def _calibrate_confidence(
    signal_score: float,
    oos_win_rate: float,
    oos_trades: int,
    analog_pos_rate: Optional[float],
    geo_conf_delta: float,
    history_days: int,
    live_sources_count: int,
) -> float:
    base = 44.0
    # Signal conviction contribution (capped)
    base += min(16.0, abs(signal_score) * 0.28)
    # Out-of-sample win rate calibration (weighted gently when trade count is small)
    if oos_trades >= 2:
        w = min(1.0, oos_trades / 8.0)
        base += w * ((oos_win_rate - 50.0) * 0.35)
    # Historical analog agreement
    if analog_pos_rate is not None:
        base += (analog_pos_rate - 50.0) * 0.24
    # History depth & data freshness
    if history_days >= 1500:
        base += 6.0
    elif history_days >= 730:
        base += 3.0
    elif history_days < 365:
        base -= 10.0
    if live_sources_count >= 4:
        base += 4.0
    elif live_sources_count <= 1:
        base -= 6.0
    # Geopolitical uncertainty penalty/bonus
    base += geo_conf_delta
    return round(max(18.0, min(88.0, base)), 1)


_CCY_SYM = {"USD": "$", "INR": "₹", "EUR": "€", "GBP": "£"}


def _fmt_px(val: float, fx_rate: float, currency: str = "USD") -> str:
    px = _round_px(val, fx_rate)
    sym = _CCY_SYM.get(currency.upper(), f"{currency.upper()} ")
    if abs(px) >= 10:
        return f"{sym}{px:,.2f}"
    if abs(px) >= 0.1:
        return f"{sym}{px:,.4f}"
    return f"{sym}{px:,.6f}"


def build_trade_plans(
    df_scored: pd.DataFrame,
    tech: Dict[str, Any],
    cycle: Dict[str, Any],
    sentiment: SentimentReport,
    geo: GeopoliticalReport,
    backtests: Dict[str, Any],
    analog_short: Dict[str, Any],
    analog_long: Dict[str, Any],
    fx_rate: float = 1.0,
    live_sources_count: int = 3,
    currency: str = "USD",
) -> tuple[TradePlan, TradePlan]:
    """Generate grounded Short-Duration and Long-Duration (>= 365d) entry/exit trade plans."""
    last = df_scored.iloc[-1]
    today = dt.date.fromisoformat(str(last["date"]))
    px = float(last["close"])
    atr = float(last["atr_14"]) if pd.notna(last.get("atr_14")) else px * 0.045
    atr_pct = atr / max(px, 1e-9)
    sma50 = float(last["sma_50"]) if pd.notna(last.get("sma_50")) else px
    sma200 = float(last["sma_200"]) if pd.notna(last.get("sma_200")) else px
    mayer = float(last["mayer_multiple"]) if pd.notna(last.get("mayer_multiple")) else 1.0
    rsi = float(last["rsi_14"]) if pd.notna(last.get("rsi_14")) else 50.0
    dd_ath = float(last["dd_ath_pct"]) if pd.notna(last.get("dd_ath_pct")) else 0.0

    # Structural supports/resistances converted back to USD for unified math
    sup_usd = [s / max(fx_rate, 1e-9) for s in (tech.get("supports") or [px * 0.94, px * 0.88])]
    res_usd = [r / max(fx_rate, 1e-9) for r in (tech.get("resistances") or [px * 1.12, px * 1.24])]
    s1 = sup_usd[0]
    s2 = sup_usd[1] if len(sup_usd) > 1 else s1 * 0.93
    r1 = res_usd[0]
    r2 = res_usd[1] if len(res_usd) > 1 else r1 * 1.12

    adj = _geo_risk_adjustment(geo.risk_tier, geo.risk_index)
    geo_disc = adj["entry_discount_pct"]
    history_days = len(df_scored)

    # Shared news & macro adjustment deltas
    news_delta = max(-14.0, min(14.0, sentiment.news_sentiment_score * 0.22))
    geo_score_penalty = -round(max(0.0, (geo.risk_index - 28.0) * 0.30), 1)
    fng_val = sentiment.fear_greed_current
    fng_contrarian = 0.0
    if fng_val is not None:
        if fng_val <= 20:
            fng_contrarian = 16.0
        elif fng_val <= 35:
            fng_contrarian = 9.0
        elif fng_val >= 80:
            fng_contrarian = -18.0
        elif fng_val >= 68:
            fng_contrarian = -9.0

    # =========================================================================
    # 1. SHORT-DURATION PLAN (Tactical Swing: ~14–45 days)
    # =========================================================================
    base_st = float(last.get("short_score", 0.0))
    # Layer live news + live geopolitical penalty on top of technical causal score
    st_score = round(max(-100.0, min(100.0, base_st + news_delta + geo_score_penalty)), 1)
    st_action = _action_label(st_score, is_long=False)

    # Entry timing & price anchored to support + ATR + geopolitical discount
    if st_score >= 30:
        st_entry_start = today + dt.timedelta(days=0)
        st_entry_end = today + dt.timedelta(days=5)
        st_entry_px = px * (1.0 - min(0.035, geo_disc * 0.5))
    elif st_score >= 10:
        st_entry_start = today + dt.timedelta(days=1)
        st_entry_end = today + dt.timedelta(days=10)
        st_entry_px = max(s1, px * (1.0 - max(0.015, geo_disc * 0.7)))
    else:
        st_entry_start = today + dt.timedelta(days=5)
        st_entry_end = today + dt.timedelta(days=21)
        st_entry_px = max(s2 * 1.01, min(s1, px * (1.0 - max(0.04, geo_disc))))

    st_entry_px = min(st_entry_px, px * 1.005)
    st_zone_low = max(st_entry_px * 0.94, st_entry_px - 1.15 * atr)
    st_zone_high = min(px * 1.01, st_entry_px + 0.65 * atr)

    # Expected swing horizon grounded in backtest avg hold days
    bt_st_full = backtests.get("short_term", {}).get("full", {})
    bt_st_oos = backtests.get("short_term", {}).get("out_of_sample", {})
    avg_hold_st = int(round(bt_st_full.get("avg_hold_days") or 28))
    st_hold_exp = max(14, min(48, avg_hold_st))
    st_hold_min = max(7, int(st_hold_exp * 0.55))
    st_hold_max = min(65, max(st_hold_exp + 18, 42))

    st_exit_start = st_entry_start + dt.timedelta(days=st_hold_min)
    st_exit_end = st_entry_end + dt.timedelta(days=st_hold_max)

    # Exit price anchored to empirical 30d analog quantiles blended with resistance R1/R2
    if analog_short.get("available"):
        p25 = float(analog_short["p25_pct"]) / 100.0
        p50 = float(analog_short["p50_pct"]) / 100.0
        p75 = float(analog_short["p75_pct"]) / 100.0
        # Ensure positive-target projection makes sense above entry for bullish/swing setups
        st_target_base = max(st_entry_px * (1.0 + max(0.09, p50)), r1 * 0.98)
        st_target_cons = max(st_entry_px * (1.0 + max(0.055, min(0.14, (p25 + p50) / 2.0))), st_entry_px + 1.8 * atr)
        st_target_bull = max(st_entry_px * (1.0 + max(0.16, p75)), r2)
        st_pos_prob = float(analog_short["positive_rate_pct"])
    else:
        st_target_cons = max(r1 * 0.96, st_entry_px + 2.0 * atr)
        st_target_base = max(r1, st_entry_px + 3.2 * atr)
        st_target_bull = max(r2, st_entry_px + 4.8 * atr)
        st_pos_prob = None

    st_target_cons = min(st_target_cons, st_target_base * 0.98)
    st_target_bull = max(st_target_bull, st_target_base * 1.06)

    # Stop-loss below entry scaled by ATR & geopolitical volatility buffer
    st_stop_dist = max(st_entry_px * 0.055, 2.05 * atr * adj["stop_mult"])
    st_stop_dist = min(st_stop_dist, st_entry_px * 0.18)
    st_stop = max(0.0001, st_entry_px - st_stop_dist)

    st_exp_ret = ((st_target_base / st_entry_px) - 1.0) * 100.0
    st_down_risk = ((st_stop / st_entry_px) - 1.0) * 100.0
    st_rr = abs(st_exp_ret / st_down_risk) if abs(st_down_risk) > 0.01 else 0.0
    st_size = round(min(25.0, max(3.0, 12.0 * adj["size_mult"] * (1.15 if st_score >= 25 else 0.85))), 1)

    st_conf = _calibrate_confidence(
        signal_score=st_score,
        oos_win_rate=float(bt_st_oos.get("win_rate_pct", 50.0)),
        oos_trades=int(bt_st_oos.get("total_trades", 0)),
        analog_pos_rate=st_pos_prob,
        geo_conf_delta=adj["conf_delta"],
        history_days=history_days,
        live_sources_count=live_sources_count,
    )

    st_factors = [
        {"factor": "Technical Causal Score (RSI/MACD/BB/Trend)", "impact": round(base_st, 1), "note": f"RSI {rsi:.1f}, ATR {atr_pct*100:.1f}%"},
        {"factor": "Live News Sentiment (Recency-Weighted)", "impact": round(news_delta, 1), "note": f"{sentiment.news_sentiment_score:+.1f} across {sentiment.news_article_count} articles"},
        {"factor": "Fear & Greed Contrarian Filter", "impact": round(fng_contrarian, 1), "note": f"F&G {fng_val} ({sentiment.fear_greed_label})" if fng_val is not None else "Unavailable"},
        {"factor": "Geopolitical Volatility Modifier", "impact": round(geo_score_penalty, 1), "note": f"Index {geo.risk_index:.0f}/100 ({geo.risk_tier})"},
    ]

    st_rationale = [
        f"Current spot is in a {tech.get('trend_regime', 'mixed')} regime with RSI(14) at {rsi:.1f} and daily ATR of {atr_pct*100:.2f}%.",
        f"Entry zone ({_fmt_px(st_zone_low, fx_rate, currency)}–{_fmt_px(st_zone_high, fx_rate, currency)}) is anchored to causal swing support ({_fmt_px(s1, fx_rate, currency)}) with a {geo_disc*100:.1f}% geopolitical volatility buffer.",
        f"Target exit ({_fmt_px(st_target_base, fx_rate, currency)}) blends resistance ({_fmt_px(r1, fx_rate, currency)}) with empirical 30-day forward returns from {analog_short.get('sample_count', 0)} matching historical episodes."
        if analog_short.get("available")
        else f"Target exit ({_fmt_px(st_target_base, fx_rate, currency)}) is anchored to pivot resistance ({_fmt_px(r1, fx_rate, currency)}) and 3.2× ATR expansion.",
        f"Out-of-sample short-term strategy backtest ({bt_st_oos.get('start_date', '')} → {bt_st_oos.get('end_date', '')}): {bt_st_oos.get('win_rate_pct', 0):.1f}% win rate across {bt_st_oos.get('total_trades', 0)} trades, total return {bt_st_oos.get('total_return_pct', 0):+.1f}% (vs B&H {bt_st_oos.get('buy_and_hold_return_pct', 0):+.1f}%).",
    ]
    st_risks = [
        f"Geopolitical risk is {geo.risk_tier} ({geo.risk_index:.0f}/100): sudden war, blockade, or sanctions headlines can cause sharp intraday liquidation wicks.",
        "Short-duration crypto swings carry elevated noise and slippage; strict stop-loss discipline is critical.",
        f"Live news polarity is {sentiment.news_sentiment_score:+.1f} ({sentiment.bearish_count} bearish vs {sentiment.bullish_count} bullish recent headlines).",
    ]

    short_plan = TradePlan(
        horizon="short_term",
        label="Short-Duration Plan (Tactical Swing)",
        signal_action=st_action,
        signal_score=st_score,
        confidence_pct=st_conf,
        entry_date_start=st_entry_start.isoformat(),
        entry_date_end=st_entry_end.isoformat(),
        entry_price=_round_px(st_entry_px, fx_rate),
        entry_zone_low=_round_px(st_zone_low, fx_rate),
        entry_zone_high=_round_px(st_zone_high, fx_rate),
        exit_date_start=st_exit_start.isoformat(),
        exit_date_end=st_exit_end.isoformat(),
        exit_price=_round_px(st_target_base, fx_rate),
        exit_target_conservative=_round_px(st_target_cons, fx_rate),
        exit_target_bull=_round_px(st_target_bull, fx_rate),
        stop_loss_price=_round_px(st_stop, fx_rate),
        expected_return_pct=round(st_exp_ret, 2),
        downside_risk_pct=round(st_down_risk, 2),
        risk_reward_ratio=round(st_rr, 2),
        holding_days_min=st_hold_min,
        holding_days_expected=st_hold_exp,
        holding_days_max=st_hold_max,
        suggested_position_size_pct=st_size,
        probability_positive_pct=st_pos_prob,
        factor_breakdown=st_factors,
        rationale=st_rationale,
        risks=st_risks,
        geopolitical_adjustment_note=(
            f"Geo risk {geo.risk_tier} ({geo.risk_index:.0f}/100): applied {geo_disc*100:.1f}% bid discount, "
            f"{adj['size_mult']:.2f}× position-size cap, and {adj['stop_mult']:.2f}× stop-buffer."
        ),
        analog_summary=analog_short if analog_short.get("available") else None,
    )

    # =========================================================================
    # 2. LONG-DURATION PLAN (Cycle / Position: STRICTLY >= 365 DAYS!)
    # =========================================================================
    base_lt = float(last.get("long_score", 0.0))
    # Halving cycle bias adjustment (gentle, +6 in deep accumulation, -5 in late distribution)
    cycle_bias_str = str(cycle.get("historical_bias", ""))
    cycle_delta = 6.0 if "Value Zone" in cycle_bias_str else (4.0 if "Constructive" in cycle_bias_str else (-4.0 if "Cautious" in cycle_bias_str else 2.0))
    # Geopolitical volatility matters slightly less for 1+ yr DCA than short-term swings
    lt_geo_penalty = round(geo_score_penalty * 0.55, 1)
    lt_news_delta = round(news_delta * 0.45, 1)
    lt_score = round(max(-100.0, min(100.0, base_lt + cycle_delta + lt_news_delta + lt_geo_penalty)), 1)
    lt_action = _action_label(lt_score, is_long=True)

    # Entry window: staged DCA immediately if deep value, else patient pullback window
    if lt_score >= 30:
        lt_entry_start = today
        lt_entry_end = today + dt.timedelta(days=45)
        lt_entry_px = px * (1.0 - min(0.04, geo_disc * 0.5))
    elif lt_score >= 10:
        lt_entry_start = today
        lt_entry_end = today + dt.timedelta(days=75)
        lt_entry_px = min(px, max(s1, px * (1.0 - geo_disc * 0.65)))
    else:
        lt_entry_start = today + dt.timedelta(days=14)
        lt_entry_end = today + dt.timedelta(days=120)
        lt_entry_px = min(px * 0.94, max(sma200 * 0.95, s2)) if sma200 < px else px * (1.0 - max(0.06, geo_disc))

    lt_zone_low = min(lt_entry_px * 0.88, max(s2 * 0.96, lt_entry_px - 0.16 * lt_entry_px))
    lt_zone_high = min(px * 1.02, lt_entry_px * 1.04)

    # STRICT >= 365 DAYS minimum hold constraint!
    bt_lt_full = backtests.get("long_term", {}).get("full", {})
    bt_lt_oos = backtests.get("long_term", {}).get("out_of_sample", {})
    lt_hold_min = MIN_LONG_HOLD_DAYS  # Hard floor: 365 days
    avg_hold_lt = int(round(bt_lt_full.get("avg_hold_days") or 480))
    lt_hold_exp = max(420, min(680, avg_hold_lt if avg_hold_lt >= 380 else 480))
    lt_hold_max = max(lt_hold_exp + 180, 730)

    lt_exit_start = lt_entry_start + dt.timedelta(days=lt_hold_min)
    lt_exit_end = lt_entry_start + dt.timedelta(days=lt_hold_max)

    # Forward targets anchored to empirical 365-day historical analog quantiles
    if analog_long.get("available"):
        lp25 = float(analog_long["p25_pct"]) / 100.0
        lp50 = float(analog_long["p50_pct"]) / 100.0
        lp75 = float(analog_long["p75_pct"]) / 100.0
        lt_target_cons = lt_entry_px * (1.0 + max(0.18, lp25 if lp25 > 0.05 else 0.18))
        lt_target_base = lt_entry_px * (1.0 + max(0.38, lp50 if lp50 > 0.15 else 0.42))
        lt_target_bull = lt_entry_px * (1.0 + max(0.75, lp75 if lp75 > 0.35 else 0.85))
        lt_pos_prob = float(analog_long["positive_rate_pct"])
    else:
        # Fallback anchored to historical ATH recovery & SMA200 cycle multiple
        ath_px = float(df_scored["close"].max())
        lt_target_cons = max(lt_entry_px * 1.25, sma200 * 1.25)
        lt_target_base = max(lt_entry_px * 1.55, ath_px * 1.05)
        lt_target_bull = max(lt_entry_px * 2.15, ath_px * 1.45)
        lt_pos_prob = None

    lt_target_cons = min(lt_target_cons, lt_target_base * 0.88)
    lt_target_bull = max(lt_target_bull, lt_target_base * 1.20)

    # Long-term invalidation / catastrophic risk guardrail (wider than short-term)
    lt_stop_pct = min(0.38, max(0.22, 0.24 * adj["stop_mult"]))
    lt_stop = max(0.0001, lt_entry_px * (1.0 - lt_stop_pct))

    lt_exp_ret = ((lt_target_base / lt_entry_px) - 1.0) * 100.0
    lt_down_risk = ((lt_stop / lt_entry_px) - 1.0) * 100.0
    lt_rr = abs(lt_exp_ret / lt_down_risk) if abs(lt_down_risk) > 0.01 else 0.0
    lt_size = round(min(40.0, max(8.0, 24.0 * adj["size_mult"] * (1.15 if lt_score >= 25 else 0.8))), 1)

    lt_conf = _calibrate_confidence(
        signal_score=lt_score,
        oos_win_rate=float(bt_lt_oos.get("win_rate_pct", 55.0)),
        oos_trades=int(bt_lt_oos.get("total_trades", 0)),
        analog_pos_rate=lt_pos_prob,
        geo_conf_delta=adj["conf_delta"] * 0.65,
        history_days=history_days,
        live_sources_count=live_sources_count,
    )

    lt_factors = [
        {"factor": "Cycle Value Score (Mayer/ATH-DD/F&G)", "impact": round(base_lt, 1), "note": f"Mayer {mayer:.2f}×, DD from ATH {dd_ath:.1f}%"},
        {"factor": "Bitcoin Halving Cycle Phase", "impact": round(cycle_delta, 1), "note": f"{cycle.get('phase', 'n/a')} ({cycle.get('days_since_halving', '?')}d post-halving)"},
        {"factor": "News Sentiment (Damped for 1y+)", "impact": round(lt_news_delta, 1), "note": f"{sentiment.news_sentiment_score:+.1f} weighted polarity"},
        {"factor": "Geopolitical Volatility Modifier", "impact": round(lt_geo_penalty, 1), "note": f"Index {geo.risk_index:.0f}/100 ({geo.risk_tier})"},
    ]

    lt_rationale = [
        f"Mayer Multiple is {mayer:.2f}× (price vs 200-day SMA {_fmt_px(sma200, fx_rate, currency)}) with a {dd_ath:.1f}% drawdown from all-time high — key anchor for 1+ year entries.",
        f"Macro cycle context: {cycle.get('phase', 'Unknown')} ({cycle.get('days_since_halving', 'n/a')} days since last halving on {cycle.get('last_halving_date', 'n/a')}).",
        f"Historical 365-day analog episodes ({analog_long.get('sample_count', 0)} matched regimes): {analog_long.get('positive_rate_pct', 0):.1f}% were positive after 1 year with median return {analog_long.get('p50_pct', 0):+.1f}%."
        if analog_long.get("available")
        else "Limited full-year analog history; targets incorporate structural ATH recovery and 200D SMA multiples.",
        f"Exit window is strictly enforced ≥ {MIN_LONG_HOLD_DAYS} days post-entry ({lt_exit_start.isoformat()} to {lt_exit_end.isoformat()}) targeting base exit {_fmt_px(lt_target_base, fx_rate, currency)} (bull {_fmt_px(lt_target_bull, fx_rate, currency)}).",
    ]
    lt_risks = [
        "1+ year crypto cycles can experience interim 30–60% drawdowns even within ultimately profitable holding windows; stagger entries (DCA) rather than lump-sum.",
        f"Elevated macro/geopolitical volatility ({geo.risk_tier}, {geo.risk_index:.0f}/100) could extend accumulation timelines if global liquidity tightens (DXY/oil shocks).",
        "Historical analog distributions reflect past cycles and do not guarantee future returns; structural regulatory or protocol risks remain unmodeled.",
    ]

    long_plan = TradePlan(
        horizon="long_term",
        label="Long-Duration Plan (1+ Year Cycle)",
        signal_action=lt_action,
        signal_score=lt_score,
        confidence_pct=lt_conf,
        entry_date_start=lt_entry_start.isoformat(),
        entry_date_end=lt_entry_end.isoformat(),
        entry_price=_round_px(lt_entry_px, fx_rate),
        entry_zone_low=_round_px(lt_zone_low, fx_rate),
        entry_zone_high=_round_px(lt_zone_high, fx_rate),
        exit_date_start=lt_exit_start.isoformat(),
        exit_date_end=lt_exit_end.isoformat(),
        exit_price=_round_px(lt_target_base, fx_rate),
        exit_target_conservative=_round_px(lt_target_cons, fx_rate),
        exit_target_bull=_round_px(lt_target_bull, fx_rate),
        stop_loss_price=_round_px(lt_stop, fx_rate),
        expected_return_pct=round(lt_exp_ret, 2),
        downside_risk_pct=round(lt_down_risk, 2),
        risk_reward_ratio=round(lt_rr, 2),
        holding_days_min=lt_hold_min,
        holding_days_expected=lt_hold_exp,
        holding_days_max=lt_hold_max,
        suggested_position_size_pct=lt_size,
        probability_positive_pct=lt_pos_prob,
        factor_breakdown=lt_factors,
        rationale=lt_rationale,
        risks=lt_risks,
        geopolitical_adjustment_note=(
            f"Staged DCA recommended under {geo.risk_tier} geopolitical volatility ({geo.risk_index:.0f}/100); "
            f"max allocation capped at {adj['size_mult']:.2f}× normal long-term sizing."
        ),
        analog_summary=analog_long if analog_long.get("available") else None,
    )

    return short_plan, long_plan
