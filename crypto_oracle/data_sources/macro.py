"""Macro-market indicators (^VIX, DXY, Gold, Crude Oil, S&P 500) for geopolitical & liquidity confirmation."""

from __future__ import annotations

import datetime as dt
import time
from typing import Dict, Tuple

import httpx
import pandas as pd

from crypto_oracle.cache import DiskCache
from crypto_oracle.config import MACRO_SYMBOLS, TTL_MACRO_SECONDS, USER_AGENT
from crypto_oracle.data_sources.market import _parse_yahoo_chart
from crypto_oracle.models import SourceStatus

HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json"}


def fetch_macro_series(
    cache: DiskCache,
    force_refresh: bool = False,
) -> Tuple[Dict[str, pd.DataFrame], SourceStatus]:
    """Fetch daily macro benchmarks (^VIX, DXY, Gold, Oil, S&P 500) for regime verification."""
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    cache_key = "macro_bundle_v1"

    if not force_refresh:
        cached, is_fresh = cache.get(cache_key, ttl_seconds=TTL_MACRO_SECONDS)
        if cached and is_fresh:
            bundle = {k: pd.DataFrame(v) for k, v in cached.items() if v}
            return bundle, SourceStatus(
                name="Macro Benchmarks (VIX/DXY/Gold/Oil/SPX)",
                status="CACHED",
                detail=f"{len(bundle)}/{len(MACRO_SYMBOLS)} series from cache",
                updated_at=now_iso,
                record_count=sum(len(df) for df in bundle.values()),
            )

    bundle: Dict[str, pd.DataFrame] = {}
    serializable: Dict[str, list] = {}
    now_ts = int(time.time())

    with httpx.Client(timeout=12.0, headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True) as client:
        for key, ticker in MACRO_SYMBOLS.items():
            for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
                try:
                    resp = client.get(
                        f"https://{host}/v8/finance/chart/{ticker}",
                        params={"period1": 1410912000, "period2": now_ts, "interval": "1d"},
                    )
                    if resp.status_code == 429:
                        continue
                    resp.raise_for_status()
                    df = _parse_yahoo_chart(resp.json())
                    if not df.empty:
                        bundle[key] = df[["date", "close"]].copy()
                        serializable[key] = bundle[key].to_dict(orient="records")
                        break
                except Exception:
                    continue

    if bundle:
        cache.set(cache_key, serializable)
        return bundle, SourceStatus(
            name="Macro Benchmarks (VIX/DXY/Gold/Oil/SPX)",
            status="LIVE",
            detail=f"{len(bundle)}/{len(MACRO_SYMBOLS)} series live from Yahoo Finance",
            updated_at=now_iso,
            record_count=sum(len(df) for df in bundle.values()),
        )

    stale, _ = cache.get(cache_key, ttl_seconds=TTL_MACRO_SECONDS, allow_stale=True)
    if stale:
        bundle = {k: pd.DataFrame(v) for k, v in stale.items() if v}
        return bundle, SourceStatus(
            name="Macro Benchmarks (VIX/DXY/Gold/Oil/SPX)",
            status="CACHED",
            detail="Network unavailable; using stale cache",
            updated_at=now_iso,
            record_count=sum(len(df) for df in bundle.values()),
        )

    return {}, SourceStatus(
        name="Macro Benchmarks (VIX/DXY/Gold/Oil/SPX)",
        status="UNAVAILABLE",
        detail="Could not fetch macro confirmation series",
        updated_at=now_iso,
    )
