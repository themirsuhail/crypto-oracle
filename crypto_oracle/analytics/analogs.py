"""Historical regime analog matcher (k-NN in standardized indicator + sentiment state space)."""

from __future__ import annotations

from typing import Any, Dict, List

import numpy as np
import pandas as pd


def find_historical_analogs(
    df_scored: pd.DataFrame,
    horizon_days: int,
    k: int = 18,
    min_separation_days: int = 30,
    fx_rate: float = 1.0,
) -> Dict[str, Any]:
    """Match today's technical + sentiment state against past distinct historical episodes.

    Returns empirical forward return quantiles (P10/P25/P50/P75/P90), % positive, and matched dates.
    """
    features = ["rsi_14", "mayer_multiple", "dd_365d_pct", "vol_30d", "ret_90d"]
    if "fng_value" in df_scored.columns and pd.notna(df_scored["fng_value"].iloc[-1]):
        if df_scored["fng_value"].notna().sum() > 250:
            features.append("fng_value")

    work = df_scored.copy().reset_index(drop=True)
    # Require valid feature row on target day and completed forward window on historical candidates
    latest_row = work.iloc[-1]
    avail_feats = [f for f in features if f in work.columns and pd.notna(latest_row.get(f))]
    if len(avail_feats) < 3 or len(work) < horizon_days + 180:
        return {
            "available": False,
            "horizon_days": horizon_days,
            "reason": f"Insufficient history for {horizon_days}d analog matching ({len(work)} days loaded)",
            "sample_count": 0,
            "matches": [],
        }

    # Candidate pool must have complete forward outcome
    cutoff = len(work) - horizon_days - 1
    cand = work.iloc[:cutoff].dropna(subset=avail_feats).copy()
    if len(cand) < 40:
        return {
            "available": False,
            "horizon_days": horizon_days,
            "reason": "Too few historical bars with complete indicators",
            "sample_count": 0,
            "matches": [],
        }

    mat = cand[avail_feats].values.astype(float)
    means = np.mean(mat, axis=0)
    stds = np.std(mat, axis=0)
    stds = np.where(stds < 1e-8, 1.0, stds)

    target_vec = np.array([float(latest_row[f]) for f in avail_feats], dtype=float)
    z_mat = (mat - means) / stds
    z_target = (target_vec - means) / stds
    dists = np.sqrt(np.sum((z_mat - z_target) ** 2, axis=1))

    cand_indices = cand.index.values
    order = np.argsort(dists)
    selected_indices: List[int] = []
    selected_dists: List[float] = []

    for pos in order:
        raw_idx = int(cand_indices[pos])
        if all(abs(raw_idx - prev) >= min_separation_days for prev in selected_indices):
            selected_indices.append(raw_idx)
            selected_dists.append(float(dists[pos]))
            if len(selected_indices) >= k:
                break

    if len(selected_indices) < 5:
        return {
            "available": False,
            "horizon_days": horizon_days,
            "reason": "Could not find enough separated historical analog episodes",
            "sample_count": len(selected_indices),
            "matches": [],
        }

    closes = work["close"].values.astype(float)
    dates = work["date"].values
    fwd_rets: List[float] = []
    matches: List[Dict[str, Any]] = []

    for idx, dist in zip(selected_indices, selected_dists):
        p0 = closes[idx]
        p1 = closes[idx + horizon_days]
        if p0 <= 0:
            continue
        ret_pct = ((p1 / p0) - 1.0) * 100.0
        fwd_rets.append(ret_pct)
        matches.append(
            {
                "date": str(dates[idx]),
                "price_at_date": round(p0 * fx_rate, 6),
                "forward_date": str(dates[idx + horizon_days]),
                "forward_return_pct": round(ret_pct, 2),
                "distance": round(dist, 2),
                "similarity_pct": round(max(1.0, min(99.0, 100.0 * np.exp(-dist / 3.0))), 1),
                "rsi_14": round(float(work["rsi_14"].iloc[idx]), 1) if pd.notna(work["rsi_14"].iloc[idx]) else None,
                "mayer_multiple": round(float(work["mayer_multiple"].iloc[idx]), 2) if pd.notna(work["mayer_multiple"].iloc[idx]) else None,
                "fng_value": int(work["fng_value"].iloc[idx]) if "fng_value" in work.columns and pd.notna(work["fng_value"].iloc[idx]) else None,
            }
        )

    arr = np.array(fwd_rets, dtype=float)
    return {
        "available": True,
        "horizon_days": horizon_days,
        "features_used": avail_feats,
        "sample_count": len(fwd_rets),
        "positive_rate_pct": round(float(np.mean(arr > 0) * 100.0), 1),
        "mean_return_pct": round(float(np.mean(arr)), 2),
        "p10_pct": round(float(np.percentile(arr, 10)), 2),
        "p25_pct": round(float(np.percentile(arr, 25)), 2),
        "p50_pct": round(float(np.percentile(arr, 50)), 2),
        "p75_pct": round(float(np.percentile(arr, 75)), 2),
        "p90_pct": round(float(np.percentile(arr, 90)), 2),
        "matches": matches[:10],
    }
