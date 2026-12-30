"""Live internet news & geopolitical headline aggregator via RSS/Atom feeds with deduplication."""

from __future__ import annotations

import datetime as dt
import email.utils
import html
import re
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Tuple

import httpx

from crypto_oracle.cache import DiskCache
from crypto_oracle.config import (
    CRYPTO_RSS_FEEDS,
    GEOPOLITICAL_RSS_QUERIES,
    TTL_NEWS_SECONDS,
    USER_AGENT,
    WORLD_NEWS_RSS_FEEDS,
    AssetSpec,
)
from crypto_oracle.models import SourceStatus

HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/xml, text/xml, */*"}
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
NORM_RE = re.compile(r"[^a-z0-9 ]+")


def _strip_html(text: str) -> str:
    if not text:
        return ""
    cleaned = TAG_RE.sub(" ", html.unescape(text))
    return WS_RE.sub(" ", cleaned).strip()


def _parse_pubdate(raw: str) -> dt.datetime:
    if raw:
        try:
            parsed = email.utils.parsedate_to_datetime(raw)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.timezone.utc)
            return parsed.astimezone(dt.timezone.utc)
        except Exception:
            pass
        try:
            iso = raw.strip().replace("Z", "+00:00")
            parsed = dt.datetime.fromisoformat(iso)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.timezone.utc)
            return parsed.astimezone(dt.timezone.utc)
        except Exception:
            pass
    return dt.datetime.now(dt.timezone.utc)


def _google_news_url(query: str) -> str:
    q = urllib.parse.quote_plus(query)
    return f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"


def parse_rss_xml(xml_text: str, default_source: str, scope: str, geo_hint: str = "") -> List[Dict[str, Any]]:
    """Parse RSS 2.0 or Atom XML safely using stdlib ElementTree."""
    articles: List[Dict[str, Any]] = []
    if not xml_text:
        return articles
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return articles

    # RSS 2.0 items
    items = root.findall(".//item")
    for item in items[:30]:
        title = _strip_html(item.findtext("title") or "")
        link = (item.findtext("link") or "").strip()
        pub_raw = item.findtext("pubDate") or item.findtext("{http://purl.org/dc/elements/1.1/}date") or ""
        desc = _strip_html(item.findtext("description") or "")[:360]
        src_el = item.find("source")
        source_name = (src_el.text.strip() if src_el is not None and src_el.text else default_source)
        # Google News titles often end with " - Source"
        if " - " in title and source_name in title:
            title = title.rsplit(" - ", 1)[0].strip()
        if not title or not link:
            continue
        pub_dt = _parse_pubdate(pub_raw)
        articles.append(
            {
                "title": title,
                "description": desc,
                "url": link,
                "source": source_name,
                "published_at": pub_dt.isoformat(),
                "scope": scope,
                "geo_hint": geo_hint,
            }
        )

    # Atom entries fallback
    if not articles:
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall(".//atom:entry", ns)[:30]:
            title = _strip_html(entry.findtext("atom:title", default="", namespaces=ns))
            link_el = entry.find("atom:link", ns)
            link = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
            pub_raw = (
                entry.findtext("atom:updated", default="", namespaces=ns)
                or entry.findtext("atom:published", default="", namespaces=ns)
            )
            desc = _strip_html(entry.findtext("atom:summary", default="", namespaces=ns))[:360]
            if not title or not link:
                continue
            pub_dt = _parse_pubdate(pub_raw)
            articles.append(
                {
                    "title": title,
                    "description": desc,
                    "url": link,
                    "source": default_source,
                    "published_at": pub_dt.isoformat(),
                    "scope": scope,
                    "geo_hint": geo_hint,
                }
            )

    return articles


def deduplicate_articles(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Remove duplicate/near-duplicate headlines preserving the earliest authoritative version."""
    seen_norms: List[set] = []
    seen_exact = set()
    output: List[Dict[str, Any]] = []

    for art in sorted(articles, key=lambda x: x.get("published_at", ""), reverse=True):
        title_norm = NORM_RE.sub("", art.get("title", "").lower()).strip()
        if not title_norm or title_norm in seen_exact:
            continue
        tokens = set(t for t in title_norm.split() if len(t) > 2)
        if not tokens:
            continue
        is_dup = False
        for prev in seen_norms:
            inter = len(tokens & prev)
            union = len(tokens | prev)
            if union > 0 and (inter / union) >= 0.72:
                is_dup = True
                break
        if is_dup:
            continue
        seen_exact.add(title_norm)
        seen_norms.append(tokens)
        output.append(art)

    return output


def fetch_news_and_geopolitics(
    spec: AssetSpec,
    cache: DiskCache,
    force_refresh: bool = False,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[SourceStatus]]:
    """Fetch coin/crypto news and world geopolitical headlines from live RSS feeds."""
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    cache_key = f"news_bundle_{spec.symbol}"
    statuses: List[SourceStatus] = []

    if not force_refresh:
        cached, is_fresh = cache.get(cache_key, ttl_seconds=TTL_NEWS_SECONDS)
        if cached and is_fresh:
            crypto_arts = cached.get("crypto", [])
            geo_arts = cached.get("geo", [])
            statuses.append(
                SourceStatus(
                    name="Internet News & Geopolitical RSS",
                    status="CACHED",
                    detail=f"{len(crypto_arts)} crypto + {len(geo_arts)} geopolitical headlines cached",
                    updated_at=now_iso,
                    record_count=len(crypto_arts) + len(geo_arts),
                )
            )
            return crypto_arts, geo_arts, statuses

    crypto_articles: List[Dict[str, Any]] = []
    geo_articles: List[Dict[str, Any]] = []
    ok_feeds = 0
    total_feeds = 0

    with httpx.Client(timeout=8.0, headers=HEADERS, follow_redirects=True) as client:
        # 1. Coin-specific Google News RSS
        tasks: List[Tuple[str, str, str, str]] = [
            ("Google News (Coin)", _google_news_url(f"{spec.news_query} price OR ETF OR regulation"), "coin", ""),
            ("Google News (Crypto Macro)", _google_news_url("cryptocurrency market bitcoin Fed inflation liquidity"), "crypto_macro", ""),
        ]
        # 2. Direct crypto RSS outlets
        for feed in CRYPTO_RSS_FEEDS:
            tasks.append((feed["name"], feed["url"], "crypto_macro", ""))
        # 3. Geopolitical risk RSS queries (wars, blockades, sanctions, sovereign stress)
        for cat, query in GEOPOLITICAL_RSS_QUERIES.items():
            tasks.append((f"Google News ({cat})", _google_news_url(query), "geopolitics", cat))
        # 4. World news RSS
        for feed in WORLD_NEWS_RSS_FEEDS:
            tasks.append((feed["name"], feed["url"], "geopolitics", ""))

        total_feeds = len(tasks)
        for source_name, url, scope, geo_hint in tasks:
            try:
                resp = client.get(url)
                if resp.status_code == 200 and resp.text:
                    parsed = parse_rss_xml(resp.text, source_name, scope, geo_hint)
                    if scope == "geopolitics":
                        geo_articles.extend(parsed)
                    else:
                        # Tag direct RSS articles that mention this specific coin as "coin"
                        for p in parsed:
                            hay = (p["title"] + " " + p["description"]).lower()
                            if spec.symbol.lower() in hay or spec.name.lower() in hay:
                                p["scope"] = "coin"
                        crypto_articles.extend(parsed)
                    ok_feeds += 1
            except Exception:
                continue

    crypto_articles = deduplicate_articles(crypto_articles)[:60]
    geo_articles = deduplicate_articles(geo_articles)[:80]

    if ok_feeds > 0:
        cache.set(cache_key, {"crypto": crypto_articles, "geo": geo_articles})
        statuses.append(
            SourceStatus(
                name="Internet News & Geopolitical RSS",
                status="LIVE",
                detail=f"{ok_feeds}/{total_feeds} feeds responded ({len(crypto_articles)} crypto, {len(geo_articles)} geopolitical)",
                updated_at=now_iso,
                record_count=len(crypto_articles) + len(geo_articles),
            )
        )
    else:
        stale, _ = cache.get(cache_key, ttl_seconds=TTL_NEWS_SECONDS, allow_stale=True)
        if stale:
            crypto_articles = stale.get("crypto", [])
            geo_articles = stale.get("geo", [])
            statuses.append(
                SourceStatus(
                    name="Internet News & Geopolitical RSS",
                    status="CACHED",
                    detail="Live feeds unreachable; using stale cache",
                    updated_at=now_iso,
                    record_count=len(crypto_articles) + len(geo_articles),
                )
            )
        else:
            statuses.append(
                SourceStatus(
                    name="Internet News & Geopolitical RSS",
                    status="UNAVAILABLE",
                    detail="All news RSS feeds failed or timed out",
                    updated_at=now_iso,
                )
            )

    return crypto_articles, geo_articles, statuses
