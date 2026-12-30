"""Tests for sentiment scoring, RSS parsing/dedupe, and geopolitical risk classification."""

import datetime as dt
import pandas as pd

from crypto_oracle.analytics.geopolitics import analyze_geopolitics, classify_geopolitical_headline
from crypto_oracle.analytics.sentiment_nlp import analyze_sentiment, score_text_sentiment
from crypto_oracle.data_sources.news import deduplicate_articles, parse_rss_xml


def test_crypto_sentiment_polarity():
    bull = score_text_sentiment("Bitcoin Spot ETF approval triggers record inflows and breakout rally")
    bear = score_text_sentiment("Major exchange hacked in exploit as SEC lawsuit sparks liquidations crash")
    assert bull > 25
    assert bear < -25


def test_rss_parsing_and_dedupe():
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>Bitcoin surges past resistance after ETF inflows - Reuters</title>
        <link>https://example.com/1</link>
        <pubDate>Tue, 29 Dec 2026 12:00:00 GMT</pubDate>
        <source>Reuters</source>
      </item>
      <item>
        <title>Bitcoin surges past resistance after ETF inflows - Bloomberg</title>
        <link>https://example.com/2</link>
        <pubDate>Tue, 29 Dec 2026 11:00:00 GMT</pubDate>
        <source>Bloomberg</source>
      </item>
    </channel></rss>"""
    parsed = parse_rss_xml(xml, "Google News", "coin")
    assert len(parsed) == 2
    deduped = deduplicate_articles(parsed)
    assert len(deduped) == 1


def test_geopolitical_classification_pillars():
    cats_war, sev_war, _ = classify_geopolitical_headline("Major missile airstrike escalates war conflict")
    assert "war_conflict" in cats_war and sev_war >= 4.0

    cats_blk, sev_blk, _ = classify_geopolitical_headline("Maritime blockade threatens Strait of Hormuz oil supply")
    assert "blockade_trade" in cats_blk and sev_blk >= 5.0

    cats_san, sev_san, _ = classify_geopolitical_headline("OFAC announces new Treasury sanctions and SWIFT asset freeze")
    assert "sanctions_controls" in cats_san and sev_san >= 4.0


def test_geopolitical_risk_increases_with_severe_news_and_vix():
    now = dt.datetime.now(dt.timezone.utc)
    calm_df = pd.DataFrame({"date": pd.date_range("2025-01-01", periods=100, freq="D").strftime("%Y-%m-%d"), "close": [100.0] * 100})
    calm_macro = {"vix": pd.DataFrame({"date": calm_df["date"], "close": [14.0] * 100})}
    stress_macro = {"vix": pd.DataFrame({"date": calm_df["date"], "close": [36.0] * 100})}

    low_rep = analyze_geopolitics([], calm_macro, calm_df, now_utc=now)
    high_news = [
        {"title": "Full-scale war invasion triggers oil blockade and sanctions", "url": "https://x/1", "source": "Test", "published_at": now.isoformat(), "description": "Emergency crisis"},
        {"title": "Red Sea blockade disrupts global shipping lanes", "url": "https://x/2", "source": "Test", "published_at": now.isoformat(), "description": "Major embargo"},
        {"title": "OFAC imposes sweeping secondary sanctions and crypto ban", "url": "https://x/3", "source": "Test", "published_at": now.isoformat(), "description": "Asset freeze"},
    ]
    high_rep = analyze_geopolitics(high_news, stress_macro, calm_df, now_utc=now)
    assert high_rep.risk_index > low_rep.risk_index + 25


def test_sentiment_fusion_uses_fng_and_news():
    now = dt.datetime.now(dt.timezone.utc)
    fng_df = pd.DataFrame({"date": ["2026-12-28", "2026-12-29"], "fng_value": [12, 10], "fng_label": ["Extreme Fear", "Extreme Fear"]})
    articles = [{"title": "Bitcoin crash sparks heavy liquidations", "description": "", "url": "https://x/1", "source": "Test", "published_at": now.isoformat(), "scope": "coin"}]
    rep = analyze_sentiment(articles, fng_df, now_utc=now)
    assert rep.fear_greed_current == 10
    assert rep.composite_score < -20
