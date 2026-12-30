"""Pydantic models for API responses and structured analytical reports."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class SourceStatus(BaseModel):
    name: str
    status: str  # "LIVE", "CACHED", "FALLBACK", "UNAVAILABLE"
    detail: str = ""
    updated_at: Optional[str] = None
    record_count: int = 0


class AssetSummary(BaseModel):
    symbol: str
    name: str
    yahoo_ticker: str
    coingecko_id: str
    current_price_usd: float
    current_price: float
    currency: str = "USD"
    fx_rate: float = 1.0
    change_24h_pct: Optional[float] = None
    change_7d_pct: Optional[float] = None
    change_30d_pct: Optional[float] = None
    change_365d_pct: Optional[float] = None
    ath_price: float
    ath_date: str
    drawdown_from_ath_pct: float
    atl_price: float
    atl_date: str
    history_start: str
    history_end: str
    history_days: int
    market_cap_usd: Optional[float] = None
    volume_24h_usd: Optional[float] = None


class TradePlan(BaseModel):
    horizon: str  # "short_term" | "long_term"
    label: str
    signal_action: str  # "ACCUMULATE", "BUY_DIP", "WAIT_FOR_PULLBACK", "HOLD_OR_TRIM", "AVOID"
    signal_score: float = Field(ge=-100, le=100)
    confidence_pct: float = Field(ge=0, le=100)
    entry_date_start: str
    entry_date_end: str
    entry_price: float
    entry_zone_low: float
    entry_zone_high: float
    exit_date_start: str
    exit_date_end: str
    exit_price: float
    exit_target_conservative: float
    exit_target_bull: float
    stop_loss_price: float
    expected_return_pct: float
    downside_risk_pct: float
    risk_reward_ratio: float
    holding_days_min: int
    holding_days_expected: int
    holding_days_max: int
    suggested_position_size_pct: float
    probability_positive_pct: Optional[float] = None
    factor_breakdown: List[Dict[str, Any]] = Field(default_factory=list)
    rationale: List[str] = Field(default_factory=list)
    risks: List[str] = Field(default_factory=list)
    geopolitical_adjustment_note: str = ""
    analog_summary: Optional[Dict[str, Any]] = None


class BacktestMetrics(BaseModel):
    strategy_name: str
    period_label: str
    start_date: str
    end_date: str
    days: int
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate_pct: float
    total_return_pct: float
    cagr_pct: float
    buy_and_hold_return_pct: float
    alpha_vs_bh_pct: float
    max_drawdown_pct: float
    buy_and_hold_max_drawdown_pct: float
    sharpe_ratio: float
    sortino_ratio: float
    profit_factor: Optional[float] = None
    avg_trade_return_pct: float
    avg_hold_days: float
    time_in_market_pct: float
    fee_slippage_roundtrip_pct: float


class BacktestTrade(BaseModel):
    entry_date: str
    entry_price: float
    exit_date: str
    exit_price: float
    hold_days: int
    gross_return_pct: float
    net_return_pct: float
    exit_reason: str
    entry_score: float
    is_open: bool = False


class OracleTrade(BaseModel):
    entry_date: str
    entry_price: float
    exit_date: str
    exit_price: float
    hold_days: int
    return_pct: float


class NewsArticle(BaseModel):
    title: str
    url: str
    source: str
    published_at: str
    age_hours: float
    sentiment_score: float  # -100 to +100
    sentiment_label: str
    recency_weight: float
    scope: str  # "coin" | "crypto_macro" | "geopolitics"
    geo_categories: List[str] = Field(default_factory=list)
    geo_severity: float = 0.0


class SentimentReport(BaseModel):
    composite_score: float  # -100 to +100
    composite_label: str
    fear_greed_current: Optional[int] = None
    fear_greed_label: Optional[str] = None
    fear_greed_7d_avg: Optional[float] = None
    fear_greed_30d_avg: Optional[float] = None
    fear_greed_percentile: Optional[float] = None
    news_sentiment_score: float
    news_article_count: int
    bullish_count: int
    bearish_count: int
    neutral_count: int
    fng_history: List[Dict[str, Any]] = Field(default_factory=list)
    articles: List[NewsArticle] = Field(default_factory=list)


class GeopoliticalReport(BaseModel):
    risk_index: float  # 0 to 100
    risk_tier: str  # LOW | MODERATE | ELEVATED | HIGH | CRITICAL
    headline_score: float
    macro_confirmation_score: float
    category_scores: Dict[str, float]
    category_labels: Dict[str, str]
    active_signals: List[str] = Field(default_factory=list)
    top_events: List[NewsArticle] = Field(default_factory=list)
    macro_indicators: Dict[str, Any] = Field(default_factory=dict)
    historical_shocks: List[Dict[str, Any]] = Field(default_factory=list)
    regime_stats: Dict[str, Any] = Field(default_factory=dict)


class FullAnalysisReport(BaseModel):
    generated_at: str
    disclaimer: str
    asset: AssetSummary
    currency: str
    fx_rate_usd_to_currency: float
    sources: List[SourceStatus]
    technical_snapshot: Dict[str, Any]
    cycle_context: Dict[str, Any]
    short_term_plan: TradePlan
    long_term_plan: TradePlan
    backtests: Dict[str, Any]
    analogs: Dict[str, Any]
    sentiment: SentimentReport
    geopolitics: GeopoliticalReport
    chart_series: List[Dict[str, Any]]
    oracle_benchmarks: Dict[str, List[OracleTrade]]
