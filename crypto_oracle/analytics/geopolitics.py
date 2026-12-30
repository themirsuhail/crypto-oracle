"""World political volatility & geopolitical risk engine (wars, blockades, sanctions, sovereign shocks)."""

from __future__ import annotations

import datetime as dt
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from crypto_oracle.analytics.sentiment_nlp import score_text_sentiment
from crypto_oracle.config import (
    GEO_CATEGORY_LABELS,
    GEO_TAXONOMY,
    HISTORICAL_SHOCK_EVENTS,
    INTENSITY_AMPLIFIERS,
)
from crypto_oracle.models import GeopoliticalReport, NewsArticle


def classify_geopolitical_headline(
    title: str,
    description: str = "",
    hint_category: str = "",
) -> Tuple[List[str], float, List[str]]:
    """Classify a headline across geopolitical shock pillars and return (categories, severity, matched_terms)."""
    text = f"{title} {description}".lower()
    matched_cats: List[str] = []
    matched_terms: List[str] = []
    raw_score = 0.0

    for cat, kw_map in GEO_TAXONOMY.items():
        cat_score = 0.0
        cat_terms: List[str] = []
        for kw, weight in kw_map.items():
            # Word-boundary aware match for short tokens like 'war', 'coup'
            hit = False
            if len(kw) <= 4 and " " not in kw:
                padded = f" {''.join(ch if ch.isalnum() else ' ' for ch in text)} "
                hit = f" {kw} " in padded
            else:
                hit = kw in text
            if hit:
                cat_score += weight
                cat_terms.append(kw)
        if cat_score > 0:
            matched_cats.append(cat)
            matched_terms.extend(cat_terms[:3])
            raw_score += cat_score
        elif cat_score < 0:
            # De-escalation headlines (ceasefire, peace deal) reduce stress slightly
            raw_score += cat_score

    if hint_category and hint_category in GEO_TAXONOMY and hint_category not in matched_cats and raw_score > 0:
        matched_cats.append(hint_category)

    amp = 1.0
    if raw_score > 0:
        for word, mult in INTENSITY_AMPLIFIERS.items():
            if word in text:
                amp = max(amp, mult)
    severity = max(0.0, min(10.0, raw_score * amp))
    return matched_cats, round(severity, 2), matched_terms


def _risk_tier(index: float) -> str:
    if index >= 78:
        return "CRITICAL"
    if index >= 60:
        return "HIGH"
    if index >= 42:
        return "ELEVATED"
    if index >= 24:
        return "MODERATE"
    return "LOW"


def _compute_macro_confirmation(macro_bundle: Dict[str, pd.DataFrame]) -> Tuple[float, Dict[str, Any], List[str]]:
    """Use VIX, Gold, Crude Oil, and USD Index to confirm whether geopolitics are stressing markets."""
    metrics: Dict[str, Any] = {}
    signals: List[str] = []
    stress_points = 0.0
    available = 0

    def last_and_chg(df: pd.DataFrame, days: int = 30) -> Tuple[Optional[float], Optional[float]]:
        if df is None or df.empty:
            return None, None
        s = pd.to_numeric(df["close"], errors="coerce").dropna()
        if s.empty:
            return None, None
        last = float(s.iloc[-1])
        chg = None
        if len(s) > days:
            prev = float(s.iloc[-1 - days])
            if prev > 0:
                chg = ((last / prev) - 1.0) * 100.0
        return last, chg

    # VIX (market fear gauge)
    vix, vix_chg = last_and_chg(macro_bundle.get("vix", pd.DataFrame()), 30)
    if vix is not None:
        available += 1
        metrics["vix"] = {"value": round(vix, 2), "change_30d_pct": round(vix_chg, 2) if vix_chg is not None else None}
        if vix >= 32:
            stress_points += 34
            signals.append(f"VIX spike at {vix:.1f} (severe equity volatility regime)")
        elif vix >= 25:
            stress_points += 24
            signals.append(f"VIX elevated at {vix:.1f} (heightened risk-off stress)")
        elif vix >= 19:
            stress_points += 12
        else:
            stress_points += 4

    # Crude Oil (war/blockade supply-shock barometer)
    oil, oil_chg = last_and_chg(macro_bundle.get("oil", pd.DataFrame()), 30)
    if oil is not None:
        available += 1
        metrics["oil"] = {"value": round(oil, 2), "change_30d_pct": round(oil_chg, 2) if oil_chg is not None else None}
        if oil_chg is not None:
            if oil_chg >= 20:
                stress_points += 28
                signals.append(f"Crude oil surged +{oil_chg:.1f}% (30d) — possible supply/blockade shock")
            elif oil_chg >= 10:
                stress_points += 18
                signals.append(f"Crude oil rising +{oil_chg:.1f}% (30d) — elevated energy risk premium")
            elif oil_chg >= 4:
                stress_points += 8

    # Gold (safe-haven rush)
    gold, gold_chg = last_and_chg(macro_bundle.get("gold", pd.DataFrame()), 30)
    if gold is not None:
        available += 1
        metrics["gold"] = {"value": round(gold, 2), "change_30d_pct": round(gold_chg, 2) if gold_chg is not None else None}
        if gold_chg is not None:
            if gold_chg >= 9:
                stress_points += 20
                signals.append(f"Gold safe-haven surge +{gold_chg:.1f}% (30d)")
            elif gold_chg >= 4:
                stress_points += 10

    # US Dollar Index (liquidity tightening hurts crypto)
    dxy, dxy_chg = last_and_chg(macro_bundle.get("dxy", pd.DataFrame()), 30)
    if dxy is not None:
        available += 1
        metrics["dxy"] = {"value": round(dxy, 2), "change_30d_pct": round(dxy_chg, 2) if dxy_chg is not None else None}
        if dxy_chg is not None:
            if dxy_chg >= 4.0:
                stress_points += 18
                signals.append(f"Strong USD surge (DXY +{dxy_chg:.1f}% / 30d) — tighter global liquidity")
            elif dxy_chg >= 2.0:
                stress_points += 10

    # S&P 500 context
    spx, spx_chg = last_and_chg(macro_bundle.get("sp500", pd.DataFrame()), 30)
    if spx is not None:
        metrics["sp500"] = {"value": round(spx, 2), "change_30d_pct": round(spx_chg, 2) if spx_chg is not None else None}

    if available == 0:
        return 35.0, metrics, signals  # neutral baseline if macro feeds missing
    # Normalize max possible score (34+28+20+18 = 100) scaled to available feeds
    max_map = {"vix": 34, "oil": 28, "gold": 20, "dxy": 18}
    denom = sum(v for k, v in max_map.items() if k in metrics) or 100
    norm = max(0.0, min(100.0, (stress_points / denom) * 100.0))
    return round(norm, 2), metrics, signals


def compute_historical_shock_study(
    df_ind: pd.DataFrame,
    macro_bundle: Dict[str, pd.DataFrame],
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Measure how this specific cryptocurrency historically reacted to real shock events and stress regimes."""
    if df_ind.empty:
        return [], {}

    df = df_ind[["date", "close"]].copy().sort_values("date").reset_index(drop=True)
    dates = df["date"].values
    closes = df["close"].values
    shocks: List[Dict[str, Any]] = []

    for ev in HISTORICAL_SHOCK_EVENTS:
        ev_date = ev["date"]
        idx_arr = np.searchsorted(dates, ev_date)
        if idx_arr >= len(df) or idx_arr < 3:
            continue
        base_px = float(closes[idx_arr])
        if base_px <= 0:
            continue

        def fwd(offset: int) -> Optional[float]:
            j = idx_arr + offset
            if j < len(df):
                return round(((float(closes[j]) / base_px) - 1.0) * 100.0, 2)
            return None

        # Max drawdown inside first 30 days after event
        end30 = min(len(df), idx_arr + 31)
        min_px = float(np.min(closes[idx_arr:end30]))
        max_dd_30 = round(((min_px / base_px) - 1.0) * 100.0, 2)

        shocks.append(
            {
                "date": str(dates[idx_arr]),
                "event": ev["event"],
                "category": GEO_CATEGORY_LABELS.get(ev["category"], ev["category"]),
                "ret_7d_pct": fwd(7),
                "ret_30d_pct": fwd(30),
                "ret_90d_pct": fwd(90),
                "max_dd_30d_pct": max_dd_30,
            }
        )

    # Dynamic stress regime stats using VIX > 25 and Oil 30d spike > 12%
    regime_stats: Dict[str, Any] = {}
    work = df_ind[["date", "close"]].copy()
    work["fwd_30d"] = (work["close"].shift(-30) / work["close"] - 1.0) * 100.0
    work["fwd_90d"] = (work["close"].shift(-90) / work["close"] - 1.0) * 100.0

    vix_df = macro_bundle.get("vix", pd.DataFrame())
    if not vix_df.empty:
        v = vix_df.rename(columns={"close": "vix"})
        merged = work.merge(v, on="date", how="left")
        merged["vix"] = merged["vix"].ffill()
        high_vix = merged[merged["vix"] >= 25].dropna(subset=["fwd_30d"])
        calm_vix = merged[merged["vix"] < 18].dropna(subset=["fwd_30d"])
        if len(high_vix) >= 20 and len(calm_vix) >= 20:
            regime_stats["high_vix_30d_avg_pct"] = round(float(high_vix["fwd_30d"].mean()), 2)
            regime_stats["high_vix_90d_avg_pct"] = round(float(high_vix["fwd_90d"].dropna().mean()), 2) if not high_vix["fwd_90d"].dropna().empty else None
            regime_stats["calm_vix_30d_avg_pct"] = round(float(calm_vix["fwd_30d"].mean()), 2)
            regime_stats["high_vix_days_observed"] = int(len(high_vix))

    oil_df = macro_bundle.get("oil", pd.DataFrame())
    if not oil_df.empty:
        o = oil_df.rename(columns={"close": "oil"}).sort_values("date")
        o["oil_30d_chg"] = o["oil"].pct_change(30) * 100.0
        merged_o = work.merge(o[["date", "oil_30d_chg"]], on="date", how="left")
        merged_o["oil_30d_chg"] = merged_o["oil_30d_chg"].ffill()
        spike = merged_o[merged_o["oil_30d_chg"] >= 12.0].dropna(subset=["fwd_30d"])
        if len(spike) >= 15:
            regime_stats["oil_spike_30d_avg_pct"] = round(float(spike["fwd_30d"].mean()), 2)
            regime_stats["oil_spike_days_observed"] = int(len(spike))

    return shocks, regime_stats


def analyze_geopolitics(
    raw_geo_articles: List[Dict[str, Any]],
    macro_bundle: Dict[str, pd.DataFrame],
    df_ind: pd.DataFrame,
    now_utc: Optional[dt.datetime] = None,
) -> GeopoliticalReport:
    """Compute 0–100 Geopolitical Volatility Index combining live headlines and macro market stress."""
    now = now_utc or dt.datetime.now(dt.timezone.utc)
    half_life_hours = 48.0
    lam = math.log(2.0) / half_life_hours

    cat_raw: Dict[str, float] = {k: 0.0 for k in GEO_TAXONOMY}
    events: List[NewsArticle] = []
    deescalations = 0

    for item in raw_geo_articles:
        title = str(item.get("title", ""))
        desc = str(item.get("description", ""))
        hint = str(item.get("geo_hint", ""))
        cats, sev, _ = classify_geopolitical_headline(title, desc, hint)
        if not cats and sev <= 0:
            if any(k in title.lower() for k in ("ceasefire", "peace deal", "truce")):
                deescalations += 1
            continue

        try:
            pub = dt.datetime.fromisoformat(str(item.get("published_at", "")).replace("Z", "+00:00"))
            if pub.tzinfo is None:
                pub = pub.replace(tzinfo=dt.timezone.utc)
        except Exception:
            pub = now
        age_hours = max(0.0, (now - pub).total_seconds() / 3600.0)
        if age_hours > 240.0:
            continue
        recency_w = math.exp(-lam * age_hours)
        eff_sev = sev * recency_w

        for c in cats:
            cat_raw[c] = cat_raw.get(c, 0.0) + eff_sev

        sent = score_text_sentiment(title, desc)
        lbl = "Negative" if sent < -10 else ("Positive" if sent > 10 else "Neutral")
        events.append(
            NewsArticle(
                title=title,
                url=str(item.get("url", "")),
                source=str(item.get("source", "World RSS")),
                published_at=pub.isoformat(),
                age_hours=round(age_hours, 1),
                sentiment_score=sent,
                sentiment_label=lbl,
                recency_weight=round(recency_w, 3),
                scope="geopolitics",
                geo_categories=cats,
                geo_severity=sev,
            )
        )

    # Saturate each category smoothly onto [0..100] calibrated for ~80 deduplicated RSS headlines
    category_scores: Dict[str, float] = {}
    for k, val in cat_raw.items():
        score = 100.0 * (1.0 - math.exp(-val / 58.0))
        category_scores[k] = round(max(0.0, min(100.0, score)), 1)

    headline_score = (
        0.32 * category_scores.get("war_conflict", 0.0)
        + 0.25 * category_scores.get("blockade_trade", 0.0)
        + 0.23 * category_scores.get("sanctions_controls", 0.0)
        + 0.20 * category_scores.get("macro_political", 0.0)
    )
    # Slight relief if de-escalation headlines are active
    headline_score = max(0.0, min(100.0, headline_score - min(10.0, deescalations * 2.5)))

    macro_score, macro_metrics, macro_signals = _compute_macro_confirmation(macro_bundle)

    # Combine 62% live geopolitical news intensity + 38% market-confirmed macro stress
    risk_index = round(max(0.0, min(100.0, 0.62 * headline_score + 0.38 * macro_score)), 1)
    tier = _risk_tier(risk_index)

    active_signals = list(macro_signals)
    for k, sc in sorted(category_scores.items(), key=lambda kv: kv[1], reverse=True):
        if sc >= 55:
            active_signals.append(f"High headline activity: {GEO_CATEGORY_LABELS[k]} ({sc:.0f}/100)")
        elif sc >= 35:
            active_signals.append(f"Moderate headline activity: {GEO_CATEGORY_LABELS[k]} ({sc:.0f}/100)")
    if deescalations > 0:
        active_signals.append(f"{deescalations} de-escalation/ceasefire headline(s) moderating risk score")

    events.sort(key=lambda e: (e.geo_severity * e.recency_weight), reverse=True)
    shocks, regime_stats = compute_historical_shock_study(df_ind, macro_bundle)

    return GeopoliticalReport(
        risk_index=risk_index,
        risk_tier=tier,
        headline_score=round(headline_score, 1),
        macro_confirmation_score=round(macro_score, 1),
        category_scores=category_scores,
        category_labels=GEO_CATEGORY_LABELS,
        active_signals=active_signals[:8],
        top_events=events[:25],
        macro_indicators=macro_metrics,
        historical_shocks=shocks,
        regime_stats=regime_stats,
    )
