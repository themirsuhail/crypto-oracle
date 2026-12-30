"""Crypto-calibrated NLP sentiment analysis with recency decay and Fear & Greed fusion."""

from __future__ import annotations

import datetime as dt
import math
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

from crypto_oracle.config import CRYPTO_SENTIMENT_LEXICON
from crypto_oracle.models import NewsArticle, SentimentReport

_analyzer = SentimentIntensityAnalyzer()
# Inject single-word crypto terms into VADER directly for smoother base scoring.
for _term, _weight in CRYPTO_SENTIMENT_LEXICON.items():
    if " " not in _term and _term not in _analyzer.lexicon:
        _analyzer.lexicon[_term] = _weight


def score_text_sentiment(title: str, description: str = "") -> float:
    """Return sentiment score in [-100, +100] combining VADER + multi-word crypto lexicon."""
    text = f"{title}. {description}".strip()
    if not text:
        return 0.0
    vader_title = _analyzer.polarity_scores(title)["compound"]
    vader_full = _analyzer.polarity_scores(text)["compound"]
    base = 0.72 * vader_title + 0.28 * vader_full

    low = text.lower()
    phrase_bonus = 0.0
    for phrase, weight in CRYPTO_SENTIMENT_LEXICON.items():
        if " " in phrase and phrase in low:
            phrase_bonus += weight * 0.14
    combined = max(-1.0, min(1.0, base + phrase_bonus))
    return round(combined * 100.0, 2)


def _sentiment_label(score: float) -> str:
    if score >= 35:
        return "Very Bullish"
    if score >= 12:
        return "Bullish"
    if score <= -35:
        return "Very Bearish"
    if score <= -12:
        return "Bearish"
    return "Neutral"


def _fng_label(value: Optional[float]) -> Optional[str]:
    if value is None:
        return None
    if value <= 24:
        return "Extreme Fear"
    if value <= 44:
        return "Fear"
    if value <= 55:
        return "Neutral"
    if value <= 74:
        return "Greed"
    return "Extreme Greed"


def analyze_sentiment(
    raw_articles: List[Dict[str, Any]],
    fng_df: pd.DataFrame,
    now_utc: Optional[dt.datetime] = None,
) -> SentimentReport:
    """Fuse Fear & Greed history with recency-weighted news sentiment."""
    now = now_utc or dt.datetime.now(dt.timezone.utc)
    half_life_hours = 36.0
    lam = math.log(2.0) / half_life_hours

    scored_articles: List[NewsArticle] = []
    weighted_sum = 0.0
    weight_total = 0.0
    bull_n = bear_n = neut_n = 0

    for item in raw_articles:
        try:
            pub = dt.datetime.fromisoformat(str(item.get("published_at", "")).replace("Z", "+00:00"))
            if pub.tzinfo is None:
                pub = pub.replace(tzinfo=dt.timezone.utc)
        except Exception:
            pub = now
        age_hours = max(0.0, (now - pub).total_seconds() / 3600.0)
        recency_w = math.exp(-lam * min(age_hours, 240.0))
        scope_w = 1.5 if item.get("scope") == "coin" else 1.0
        w = recency_w * scope_w

        score = score_text_sentiment(str(item.get("title", "")), str(item.get("description", "")))
        lbl = _sentiment_label(score)
        if score >= 12:
            bull_n += 1
        elif score <= -12:
            bear_n += 1
        else:
            neut_n += 1

        weighted_sum += score * w
        weight_total += w
        scored_articles.append(
            NewsArticle(
                title=str(item.get("title", "")),
                url=str(item.get("url", "")),
                source=str(item.get("source", "RSS")),
                published_at=pub.isoformat(),
                age_hours=round(age_hours, 1),
                sentiment_score=score,
                sentiment_label=lbl,
                recency_weight=round(recency_w, 3),
                scope=str(item.get("scope", "crypto_macro")),
            )
        )

    scored_articles.sort(key=lambda a: (a.scope == "coin", a.recency_weight), reverse=True)
    news_score = round(weighted_sum / weight_total, 2) if weight_total > 0 else 0.0

    # Fear & Greed stats
    fng_curr: Optional[int] = None
    fng_7d: Optional[float] = None
    fng_30d: Optional[float] = None
    fng_pct: Optional[float] = None
    fng_history: List[Dict[str, Any]] = []
    fng_norm = 0.0

    if not fng_df.empty and "fng_value" in fng_df.columns:
        vals = pd.to_numeric(fng_df["fng_value"], errors="coerce").dropna()
        if not vals.empty:
            fng_curr = int(vals.iloc[-1])
            fng_7d = round(float(vals.tail(7).mean()), 1)
            fng_30d = round(float(vals.tail(30).mean()), 1)
            fng_pct = round(float((vals <= fng_curr).mean() * 100.0), 1)
            # Map [0..100] -> [-100..+100]
            fng_norm = (fng_curr - 50.0) * 2.0
            tail = fng_df.tail(365)
            fng_history = [
                {"date": str(r["date"]), "value": int(r["fng_value"]), "label": str(r.get("fng_label", ""))}
                for _, r in tail.iterrows()
            ]

    if fng_curr is not None and scored_articles:
        composite = round(0.58 * fng_norm + 0.42 * news_score, 2)
    elif fng_curr is not None:
        composite = round(fng_norm, 2)
    else:
        composite = news_score

    return SentimentReport(
        composite_score=composite,
        composite_label=_sentiment_label(composite),
        fear_greed_current=fng_curr,
        fear_greed_label=_fng_label(fng_curr),
        fear_greed_7d_avg=fng_7d,
        fear_greed_30d_avg=fng_30d,
        fear_greed_percentile=fng_pct,
        news_sentiment_score=news_score,
        news_article_count=len(scored_articles),
        bullish_count=bull_n,
        bearish_count=bear_n,
        neutral_count=neut_n,
        fng_history=fng_history,
        articles=scored_articles[:40],
    )
