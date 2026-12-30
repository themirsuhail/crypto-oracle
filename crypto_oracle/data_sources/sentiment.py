"""Crypto Fear & Greed Index full historical series loader (Alternative.me)."""

from __future__ import annotations

import datetime as dt
from typing import Tuple

import httpx
import pandas as pd

from crypto_oracle.cache import DiskCache
from crypto_oracle.config import TTL_FNG_SECONDS, USER_AGENT
from crypto_oracle.models import SourceStatus

HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json"}


def fetch_fear_and_greed_history(
    cache: DiskCache,
    force_refresh: bool = False,
) -> Tuple[pd.DataFrame, SourceStatus]:
    """Fetch complete daily Fear & Greed history (since Feb 2018) from Alternative.me."""
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    cache_key = "fng_history_all"

    if not force_refresh:
        cached, is_fresh = cache.get(cache_key, ttl_seconds=TTL_FNG_SECONDS)
        if cached and is_fresh:
            df = pd.DataFrame(cached)
            return df, SourceStatus(
                name="Crypto Fear & Greed Index",
                status="CACHED",
                detail=f"Cached daily series ({df['date'].iloc[0]} to {df['date'].iloc[-1]})",
                updated_at=now_iso,
                record_count=len(df),
            )

    try:
        with httpx.Client(timeout=12.0, headers=HEADERS, follow_redirects=True) as client:
            resp = client.get("https://api.alternative.me/fng/", params={"limit": 0})
            resp.raise_for_status()
            payload = resp.json()
        raw_items = payload.get("data") or []
        rows = []
        for item in raw_items:
            try:
                ts = int(item["timestamp"])
                val = int(item["value"])
                cls = str(item.get("value_classification", ""))
                date_str = dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).strftime("%Y-%m-%d")
                rows.append({"date": date_str, "fng_value": val, "fng_label": cls})
            except Exception:
                continue
        if rows:
            df = pd.DataFrame(rows).drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)
            cache.set(cache_key, df.to_dict(orient="records"))
            return df, SourceStatus(
                name="Crypto Fear & Greed Index",
                status="LIVE",
                detail=f"Alternative.me ({df['date'].iloc[0]} to {df['date'].iloc[-1]})",
                updated_at=now_iso,
                record_count=len(df),
            )
    except Exception as exc:
        stale, _ = cache.get(cache_key, ttl_seconds=TTL_FNG_SECONDS, allow_stale=True)
        if stale:
            df = pd.DataFrame(stale)
            return df, SourceStatus(
                name="Crypto Fear & Greed Index",
                status="CACHED",
                detail=f"Network unavailable; stale cache ({str(exc)[:60]})",
                updated_at=now_iso,
                record_count=len(df),
            )
        return pd.DataFrame(), SourceStatus(
            name="Crypto Fear & Greed Index",
            status="UNAVAILABLE",
            detail=str(exc)[:120],
            updated_at=now_iso,
        )

    return pd.DataFrame(), SourceStatus(
        name="Crypto Fear & Greed Index",
        status="UNAVAILABLE",
        detail="Empty response from Alternative.me",
        updated_at=now_iso,
    )
