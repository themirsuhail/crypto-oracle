"""Historical cryptocurrency OHLCV fetcher, CoinGecko metadata/search, and FX rate loader."""

from __future__ import annotations

import datetime as dt
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx
import pandas as pd

from crypto_oracle.cache import DiskCache
from crypto_oracle.config import (
    POPULAR_ASSETS,
    TTL_FX_SECONDS,
    TTL_MARKET_SECONDS,
    USER_AGENT,
    AssetSpec,
)
from crypto_oracle.models import SourceStatus

HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json"}


def resolve_asset(query: str, cache: Optional[DiskCache] = None) -> AssetSpec:
    """Resolve a ticker or name (e.g. 'BTC', 'bitcoin', 'SOL-USD', 'pepe') into an AssetSpec."""
    raw = query.strip()
    upper = raw.upper()
    cleaned = upper.replace("-USD", "").replace("/USD", "").replace("USDT", "")
    if cleaned in POPULAR_ASSETS:
        return POPULAR_ASSETS[cleaned]

    # Try dynamic CoinGecko search so any cryptocurrency can be analyzed.
    cg_cache = cache or DiskCache()
    cache_key = f"cg_search_{cleaned.lower()}"
    cached, _ = cg_cache.get(cache_key, ttl_seconds=86400)
    if cached:
        return AssetSpec(**cached)

    try:
        with httpx.Client(timeout=8.0, headers=HEADERS, follow_redirects=True) as client:
            resp = client.get("https://api.coingecko.com/api/v3/search", params={"query": raw})
            if resp.status_code == 200:
                coins = resp.json().get("coins") or []
                best = None
                for c in coins:
                    if str(c.get("symbol", "")).upper() == cleaned:
                        best = c
                        break
                if best is None and coins:
                    best = coins[0]
                if best:
                    sym = str(best.get("symbol", cleaned)).upper()
                    spec = AssetSpec(
                        symbol=sym,
                        name=str(best.get("name", sym)),
                        yahoo_ticker=f"{sym}-USD",
                        coingecko_id=str(best.get("id", sym.lower())),
                        news_query=f"{best.get('name', sym)} {sym} crypto",
                        binance_pair=f"{sym}USDT",
                    )
                    cg_cache.set(cache_key, spec.__dict__)
                    return spec
    except Exception:
        pass

    return AssetSpec(
        symbol=cleaned,
        name=cleaned,
        yahoo_ticker=f"{cleaned}-USD",
        coingecko_id=cleaned.lower(),
        news_query=f"{cleaned} cryptocurrency",
        binance_pair=f"{cleaned}USDT",
    )


def search_assets(query: str) -> List[Dict[str, Any]]:
    """Search popular catalog first, then supplement with CoinGecko live search."""
    q = query.strip().lower()
    results: List[Dict[str, Any]] = []
    seen = set()

    for spec in POPULAR_ASSETS.values():
        if not q or q in spec.symbol.lower() or q in spec.name.lower():
            if spec.symbol not in seen:
                seen.add(spec.symbol)
                results.append(
                    {
                        "symbol": spec.symbol,
                        "name": spec.name,
                        "yahoo_ticker": spec.yahoo_ticker,
                        "coingecko_id": spec.coingecko_id,
                    }
                )

    if q and len(results) < 10:
        try:
            with httpx.Client(timeout=6.0, headers=HEADERS, follow_redirects=True) as client:
                resp = client.get("https://api.coingecko.com/api/v3/search", params={"query": query})
                if resp.status_code == 200:
                    for c in (resp.json().get("coins") or [])[:12]:
                        sym = str(c.get("symbol", "")).upper()
                        if sym and sym not in seen:
                            seen.add(sym)
                            results.append(
                                {
                                    "symbol": sym,
                                    "name": str(c.get("name", sym)),
                                    "yahoo_ticker": f"{sym}-USD",
                                    "coingecko_id": str(c.get("id", "")),
                                }
                            )
        except Exception:
            pass

    return results[:15]


def _parse_yahoo_chart(payload: Dict[str, Any]) -> pd.DataFrame:
    result_list = (payload.get("chart") or {}).get("result") or []
    if not result_list:
        return pd.DataFrame()
    result = result_list[0]
    timestamps = result.get("timestamp") or []
    quotes = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    opens = quotes.get("open") or []
    highs = quotes.get("high") or []
    lows = quotes.get("low") or []
    closes = quotes.get("close") or []
    volumes = quotes.get("volume") or []

    rows = []
    for i, ts in enumerate(timestamps):
        c = closes[i] if i < len(closes) else None
        if c is None or c <= 0:
            continue
        o = opens[i] if i < len(opens) and opens[i] is not None and opens[i] > 0 else c
        h = highs[i] if i < len(highs) and highs[i] is not None and highs[i] > 0 else max(o, c)
        l = lows[i] if i < len(lows) and lows[i] is not None and lows[i] > 0 else min(o, c)
        v = volumes[i] if i < len(volumes) and volumes[i] is not None else 0.0
        date_str = dt.datetime.fromtimestamp(int(ts), tz=dt.timezone.utc).strftime("%Y-%m-%d")
        rows.append(
            {
                "date": date_str,
                "open": float(o),
                "high": float(max(h, o, c)),
                "low": float(min(l, o, c)),
                "close": float(c),
                "volume": float(max(0.0, v)),
            }
        )

    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    # Deduplicate same UTC calendar date keeping latest intraday snapshot.
    df = df.drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)
    return df


def _fetch_yahoo_history(ticker: str) -> pd.DataFrame:
    now_ts = int(time.time())
    # 2010-01-01 covers full crypto history while ensuring daily bars.
    params = {"period1": 1262304000, "period2": now_ts, "interval": "1d"}
    last_exc: Optional[Exception] = None
    with httpx.Client(timeout=15.0, headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True) as client:
        for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
            try:
                url = f"https://{host}/v8/finance/chart/{ticker}"
                resp = client.get(url, params=params)
                if resp.status_code == 429:
                    time.sleep(0.4)
                    resp = client.get(url, params=params)
                resp.raise_for_status()
                df = _parse_yahoo_chart(resp.json())
                if not df.empty:
                    return df
            except Exception as exc:
                last_exc = exc
                continue
    if last_exc:
        raise last_exc
    return pd.DataFrame()


def _fetch_coingecko_history(coingecko_id: str) -> pd.DataFrame:
    """Fallback daily OHLC approximation using CoinGecko free tier (up to 365 days)."""
    url = f"https://api.coingecko.com/api/v3/coins/{coingecko_id}/market_chart"
    params = {"vs_currency": "usd", "days": 365, "interval": "daily"}
    with httpx.Client(timeout=12.0, headers=HEADERS, follow_redirects=True) as client:
        resp = client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
    prices = data.get("prices") or []
    volumes = data.get("total_volumes") or []
    vol_map = {
        dt.datetime.fromtimestamp(int(ts) / 1000, tz=dt.timezone.utc).strftime("%Y-%m-%d"): float(val)
        for ts, val in volumes
        if val is not None
    }
    rows = []
    for ts, px in prices:
        if px is None or px <= 0:
            continue
        date_str = dt.datetime.fromtimestamp(int(ts) / 1000, tz=dt.timezone.utc).strftime("%Y-%m-%d")
        fpx = float(px)
        rows.append(
            {
                "date": date_str,
                "open": fpx,
                "high": fpx,
                "low": fpx,
                "close": fpx,
                "volume": vol_map.get(date_str, 0.0),
            }
        )
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)


def _fetch_binance_history(pair: str) -> pd.DataFrame:
    """Optional fallback for regions where Binance public API is reachable."""
    if not pair:
        return pd.DataFrame()
    url = "https://api.binance.com/api/v3/klines"
    params = {"symbol": pair, "interval": "1d", "limit": 1000}
    with httpx.Client(timeout=6.0, headers=HEADERS, follow_redirects=True) as client:
        resp = client.get(url, params=params)
        resp.raise_for_status()
        raw = resp.json()
    rows = []
    for item in raw:
        date_str = dt.datetime.fromtimestamp(int(item[0]) / 1000, tz=dt.timezone.utc).strftime("%Y-%m-%d")
        rows.append(
            {
                "date": date_str,
                "open": float(item[1]),
                "high": float(item[2]),
                "low": float(item[3]),
                "close": float(item[4]),
                "volume": float(item[5]),
            }
        )
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)


def _fetch_coingecko_meta(coingecko_id: str) -> Dict[str, Any]:
    url = "https://api.coingecko.com/api/v3/coins/markets"
    params = {"vs_currency": "usd", "ids": coingecko_id, "sparkline": "false"}
    with httpx.Client(timeout=8.0, headers=HEADERS, follow_redirects=True) as client:
        resp = client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
    if data and isinstance(data, list):
        item = data[0]
        return {
            "market_cap_usd": item.get("market_cap"),
            "volume_24h_usd": item.get("total_volume"),
            "current_price_cg": item.get("current_price"),
            "name": item.get("name"),
        }
    return {}


def fetch_ohlcv_history(
    spec: AssetSpec,
    cache: DiskCache,
    force_refresh: bool = False,
) -> Tuple[pd.DataFrame, Dict[str, Any], List[SourceStatus]]:
    """Fetch full daily OHLCV history + optional market-cap metadata with explicit source status."""
    statuses: List[SourceStatus] = []
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    cache_key = f"ohlcv_{spec.yahoo_ticker}"
    meta_key = f"cg_meta_{spec.coingecko_id}"

    df = pd.DataFrame()
    if not force_refresh:
        cached_rows, is_fresh = cache.get(cache_key, ttl_seconds=TTL_MARKET_SECONDS)
        if cached_rows and is_fresh:
            df = pd.DataFrame(cached_rows)
            statuses.append(
                SourceStatus(
                    name=f"Yahoo Finance ({spec.yahoo_ticker})",
                    status="CACHED",
                    detail="Served from fresh local cache",
                    updated_at=now_iso,
                    record_count=len(df),
                )
            )

    if df.empty:
        try:
            df = _fetch_yahoo_history(spec.yahoo_ticker)
            if not df.empty:
                cache.set(cache_key, df.to_dict(orient="records"))
                statuses.append(
                    SourceStatus(
                        name=f"Yahoo Finance ({spec.yahoo_ticker})",
                        status="LIVE",
                        detail=f"Full daily OHLCV ({df['date'].iloc[0]} to {df['date'].iloc[-1]})",
                        updated_at=now_iso,
                        record_count=len(df),
                    )
                )
        except Exception as exc:
            statuses.append(
                SourceStatus(
                    name=f"Yahoo Finance ({spec.yahoo_ticker})",
                    status="UNAVAILABLE",
                    detail=str(exc)[:120],
                    updated_at=now_iso,
                )
            )

    # Fallback 1: Binance klines (if reachable in host region)
    if df.empty and spec.binance_pair:
        try:
            df = _fetch_binance_history(spec.binance_pair)
            if not df.empty:
                cache.set(cache_key, df.to_dict(orient="records"))
                statuses.append(
                    SourceStatus(
                        name=f"Binance ({spec.binance_pair})",
                        status="FALLBACK",
                        detail="Daily OHLCV fallback (up to 1000 days)",
                        updated_at=now_iso,
                        record_count=len(df),
                    )
                )
        except Exception:
            pass

    # Fallback 2: CoinGecko 365d daily history
    if df.empty and spec.coingecko_id:
        try:
            df = _fetch_coingecko_history(spec.coingecko_id)
            if not df.empty:
                cache.set(cache_key, df.to_dict(orient="records"))
                statuses.append(
                    SourceStatus(
                        name=f"CoinGecko ({spec.coingecko_id})",
                        status="FALLBACK",
                        detail="365-day daily price fallback (close-only OHLC)",
                        updated_at=now_iso,
                        record_count=len(df),
                    )
                )
        except Exception as exc:
            statuses.append(
                SourceStatus(
                    name=f"CoinGecko ({spec.coingecko_id})",
                    status="UNAVAILABLE",
                    detail=str(exc)[:120],
                    updated_at=now_iso,
                )
            )

    # Last resort: stale cache if network is down
    if df.empty:
        stale_rows, _ = cache.get(cache_key, ttl_seconds=TTL_MARKET_SECONDS, allow_stale=True)
        if stale_rows:
            df = pd.DataFrame(stale_rows)
            statuses.append(
                SourceStatus(
                    name=f"Local Stale Cache ({spec.symbol})",
                    status="CACHED",
                    detail="Network unavailable; using previous cached history",
                    updated_at=now_iso,
                    record_count=len(df),
                )
            )

    # Enrich with CoinGecko market cap & 24h volume (non-fatal)
    meta: Dict[str, Any] = {}
    if not force_refresh:
        cached_meta, is_fresh = cache.get(meta_key, ttl_seconds=TTL_MARKET_SECONDS)
        if cached_meta and is_fresh:
            meta = cached_meta
    if not meta and spec.coingecko_id:
        try:
            meta = _fetch_coingecko_meta(spec.coingecko_id)
            if meta:
                cache.set(meta_key, meta)
        except Exception:
            stale_meta, _ = cache.get(meta_key, ttl_seconds=TTL_MARKET_SECONDS, allow_stale=True)
            if stale_meta:
                meta = stale_meta

    return df, meta, statuses


def fetch_fx_rate(currency: str, cache: DiskCache, force_refresh: bool = False) -> Tuple[float, SourceStatus]:
    """Fetch USD -> target currency rate (e.g., INR). USD returns 1.0 immediately."""
    code = currency.strip().upper() or "USD"
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    if code == "USD":
        return 1.0, SourceStatus(name="FX USD", status="LIVE", detail="Base currency (1.0)", updated_at=now_iso, record_count=1)

    cache_key = f"fx_usd_{code}"
    if not force_refresh:
        cached, is_fresh = cache.get(cache_key, ttl_seconds=TTL_FX_SECONDS)
        if cached and is_fresh:
            return float(cached["rate"]), SourceStatus(
                name=f"FX USD/{code} (Frankfurter)",
                status="CACHED",
                detail=f"Rate date {cached.get('date', 'n/a')}",
                updated_at=now_iso,
                record_count=1,
            )

    try:
        with httpx.Client(timeout=8.0, headers=HEADERS, follow_redirects=True) as client:
            resp = client.get("https://api.frankfurter.app/latest", params={"from": "USD", "to": code})
            resp.raise_for_status()
            data = resp.json()
        rate = float((data.get("rates") or {})[code])
        cache.set(cache_key, {"rate": rate, "date": data.get("date")})
        return rate, SourceStatus(
            name=f"FX USD/{code} (Frankfurter)",
            status="LIVE",
            detail=f"1 USD = {rate:.2f} {code} ({data.get('date')})",
            updated_at=now_iso,
            record_count=1,
        )
    except Exception as exc:
        stale, _ = cache.get(cache_key, ttl_seconds=TTL_FX_SECONDS, allow_stale=True)
        if stale:
            return float(stale["rate"]), SourceStatus(
                name=f"FX USD/{code} (Stale Cache)",
                status="CACHED",
                detail=f"Network error; cached rate {stale.get('date', '')}",
                updated_at=now_iso,
                record_count=1,
            )
        return 1.0, SourceStatus(
            name=f"FX USD/{code}",
            status="UNAVAILABLE",
            detail=f"Falling back to USD: {str(exc)[:80]}",
            updated_at=now_iso,
        )
