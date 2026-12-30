"""Central configuration, supported assets, feed definitions, and geopolitical taxonomy."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Dict, List


@dataclass(frozen=True)
class AssetSpec:
    symbol: str
    name: str
    yahoo_ticker: str
    coingecko_id: str
    news_query: str
    binance_pair: str = ""


POPULAR_ASSETS: Dict[str, AssetSpec] = {
    "BTC": AssetSpec("BTC", "Bitcoin", "BTC-USD", "bitcoin", "Bitcoin BTC cryptocurrency", "BTCUSDT"),
    "ETH": AssetSpec("ETH", "Ethereum", "ETH-USD", "ethereum", "Ethereum ETH cryptocurrency", "ETHUSDT"),
    "SOL": AssetSpec("SOL", "Solana", "SOL-USD", "solana", "Solana SOL crypto", "SOLUSDT"),
    "BNB": AssetSpec("BNB", "BNB", "BNB-USD", "binancecoin", "Binance BNB crypto", "BNBUSDT"),
    "XRP": AssetSpec("XRP", "XRP", "XRP-USD", "ripple", "XRP Ripple cryptocurrency", "XRPUSDT"),
    "ADA": AssetSpec("ADA", "Cardano", "ADA-USD", "cardano", "Cardano ADA crypto", "ADAUSDT"),
    "AVAX": AssetSpec("AVAX", "Avalanche", "AVAX-USD", "avalanche-2", "Avalanche AVAX crypto", "AVAXUSDT"),
    "LINK": AssetSpec("LINK", "Chainlink", "LINK-USD", "chainlink", "Chainlink LINK crypto", "LINKUSDT"),
    "DOGE": AssetSpec("DOGE", "Dogecoin", "DOGE-USD", "dogecoin", "Dogecoin DOGE crypto", "DOGEUSDT"),
    "DOT": AssetSpec("DOT", "Polkadot", "DOT-USD", "polkadot", "Polkadot DOT crypto", "DOTUSDT"),
    "MATIC": AssetSpec("MATIC", "Polygon", "POL-USD", "polygon-ecosystem-token", "Polygon POL MATIC crypto", "POLUSDT"),
    "POL": AssetSpec("POL", "Polygon", "POL-USD", "polygon-ecosystem-token", "Polygon POL crypto", "POLUSDT"),
    "LTC": AssetSpec("LTC", "Litecoin", "LTC-USD", "litecoin", "Litecoin LTC crypto", "LTCUSDT"),
    "BCH": AssetSpec("BCH", "Bitcoin Cash", "BCH-USD", "bitcoin-cash", "Bitcoin Cash BCH crypto", "BCHUSDT"),
    "UNI": AssetSpec("UNI", "Uniswap", "UNI-USD", "uniswap", "Uniswap UNI crypto", "UNIUSDT"),
    "SUI": AssetSpec("SUI", "Sui", "SUI20947-USD", "sui", "Sui SUI crypto blockchain", "SUIUSDT"),
    "TRX": AssetSpec("TRX", "TRON", "TRX-USD", "tron", "TRON TRX crypto", "TRXUSDT"),
    "TON": AssetSpec("TON", "Toncoin", "TON11419-USD", "the-open-network", "Toncoin TON crypto", "TONUSDT"),
}

# Macro series used to cross-confirm geopolitical stress and liquidity conditions.
MACRO_SYMBOLS: Dict[str, str] = {
    "vix": "^VIX",
    "dxy": "DX-Y.NYB",
    "gold": "GC=F",
    "oil": "CL=F",
    "sp500": "^GSPC",
}

# Reliable public RSS feeds (checked gracefully with timeouts).
CRYPTO_RSS_FEEDS: List[Dict[str, str]] = [
    {"name": "CoinTelegraph", "url": "https://cointelegraph.com/rss"},
    {"name": "Decrypt", "url": "https://decrypt.co/feed"},
]

WORLD_NEWS_RSS_FEEDS: List[Dict[str, str]] = [
    {"name": "BBC World", "url": "https://feeds.bbci.co.uk/news/world/rss.xml"},
]

# Google News RSS query templates for geopolitical volatility monitoring.
GEOPOLITICAL_RSS_QUERIES: Dict[str, str] = {
    "war_conflict": '(war OR invasion OR airstrike OR missile OR "military conflict" OR ceasefire) world news',
    "blockade_trade": '(blockade OR "Strait of Hormuz" OR "Red Sea" OR embargo OR "trade war" OR tariffs OR "shipping disruption")',
    "sanctions_controls": '(sanctions OR OFAC OR "asset freeze" OR "SWIFT" OR "export ban" OR "crypto ban" OR "capital controls")',
    "macro_political": '("sovereign debt" OR "currency crisis" OR coup OR "emergency rate" OR "debt ceiling" OR "oil shock")',
}

# Keyword taxonomy & severity weights for geopolitical scoring (0..100).
GEO_TAXONOMY: Dict[str, Dict[str, float]] = {
    "war_conflict": {
        "war": 3.0,
        "invasion": 3.5,
        "nuclear": 4.0,
        "missile": 2.6,
        "airstrike": 2.5,
        "airstrikes": 2.5,
        "military": 1.6,
        "troops": 1.5,
        "combat": 2.0,
        "offensive": 1.8,
        "bombing": 2.6,
        "artillery": 2.0,
        "drone attack": 2.5,
        "escalation": 2.2,
        "escalates": 2.2,
        "escalating": 2.2,
        "conflict": 1.5,
        "ceasefire": -1.4,
        "peace deal": -1.8,
        "truce": -1.2,
    },
    "blockade_trade": {
        "blockade": 3.5,
        "strait of hormuz": 3.8,
        "red sea": 2.8,
        "suez": 2.5,
        "embargo": 3.2,
        "shipping disruption": 2.6,
        "shipping lane": 2.0,
        "oil supply": 2.5,
        "port closure": 2.8,
        "tariff": 2.1,
        "tariffs": 2.2,
        "trade war": 2.8,
        "retaliatory tariff": 2.8,
        "supply shock": 2.6,
        "chokepoint": 2.6,
    },
    "sanctions_controls": {
        "sanctions": 2.6,
        "sanctioned": 2.5,
        "ofac": 2.8,
        "asset freeze": 3.0,
        "swift": 2.5,
        "export ban": 2.7,
        "crypto ban": 3.4,
        "capital controls": 3.1,
        "blacklist": 2.2,
        "treasury sanctions": 2.9,
        "secondary sanctions": 3.0,
        "seizure": 2.0,
        "crackdown": 2.0,
    },
    "macro_political": {
        "coup": 3.2,
        "martial law": 3.3,
        "sovereign default": 3.6,
        "debt crisis": 2.9,
        "debt ceiling": 2.2,
        "government shutdown": 2.0,
        "emergency rate": 3.0,
        "currency crisis": 3.0,
        "bank run": 3.4,
        "banking crisis": 3.2,
        "political unrest": 2.2,
        "regime change": 2.7,
        "inflation shock": 2.6,
        "oil shock": 3.0,
        "hyperinflation": 3.2,
    },
}

GEO_CATEGORY_LABELS: Dict[str, str] = {
    "war_conflict": "Wars & Armed Conflict",
    "blockade_trade": "Blockades & Trade Shocks",
    "sanctions_controls": "Sanctions & Capital Controls",
    "macro_political": "Sovereign & Macro-Political Stress",
}

INTENSITY_AMPLIFIERS: Dict[str, float] = {
    "breaking": 1.25,
    "urgent": 1.2,
    "major": 1.2,
    "massive": 1.25,
    "unprecedented": 1.35,
    "emergency": 1.3,
    "surge": 1.2,
    "surges": 1.2,
    "sparks": 1.15,
    "plunges": 1.25,
    "crash": 1.25,
    "global": 1.15,
    "full-scale": 1.35,
    "direct": 1.15,
}

# Crypto-specific sentiment adjustments layered on top of VADER compound scores.
CRYPTO_SENTIMENT_LEXICON: Dict[str, float] = {
    "etf approval": 2.4,
    "approved etf": 2.4,
    "spot etf": 1.2,
    "inflows": 1.8,
    "record inflows": 2.5,
    "accumulation": 1.6,
    "accumulating": 1.5,
    "halving": 1.1,
    "breakout": 1.8,
    "bullish": 2.0,
    "all-time high": 2.1,
    "adoption": 1.6,
    "institutional": 1.3,
    "rate cut": 1.7,
    "rate cuts": 1.7,
    "dovish": 1.5,
    "upgrade": 1.3,
    "partnership": 1.2,
    "rebound": 1.4,
    "rally": 1.7,
    "recovery": 1.4,
    "outflows": -1.7,
    "record outflows": -2.4,
    "liquidation": -2.2,
    "liquidations": -2.2,
    "capitulation": -2.0,
    "bearish": -2.0,
    "sell-off": -2.1,
    "selloff": -2.1,
    "hack": -2.8,
    "hacked": -2.8,
    "exploit": -2.7,
    "rug pull": -3.2,
    "insolvent": -3.0,
    "bankruptcy": -3.0,
    "sec lawsuit": -2.4,
    "delist": -2.5,
    "delisting": -2.5,
    "ban": -2.3,
    "crackdown": -2.1,
    "hawkish": -1.6,
    "rate hike": -1.8,
    "sanctions": -1.8,
    "blockade": -2.0,
    "war": -1.9,
    "missile": -1.7,
    "tariff": -1.4,
    "tariffs": -1.4,
    "plunge": -2.2,
    "plunges": -2.2,
    "crash": -2.6,
    "crashes": -2.6,
    "dump": -1.9,
    "whale dump": -2.3,
    "fraud": -2.8,
    "scam": -2.8,
}

# Verified major historical global shock dates for dynamic coin reaction event studies.
HISTORICAL_SHOCK_EVENTS: List[Dict[str, str]] = [
    {"date": "2020-03-09", "event": "COVID-19 Global Lockdown Shock", "category": "macro_political"},
    {"date": "2022-02-24", "event": "Russia-Ukraine War Escalation", "category": "war_conflict"},
    {"date": "2022-05-09", "event": "Terra/Luna Systemic Collapse", "category": "macro_political"},
    {"date": "2022-11-08", "event": "FTX Liquidity & Contagion Shock", "category": "macro_political"},
    {"date": "2023-03-10", "event": "US Regional Banking (SVB) Crisis", "category": "macro_political"},
    {"date": "2023-10-07", "event": "Middle East Conflict Escalation", "category": "war_conflict"},
    {"date": "2023-12-18", "event": "Red Sea Shipping Blockade", "category": "blockade_trade"},
    {"date": "2025-04-02", "event": "Broad Global Tariff Shock", "category": "blockade_trade"},
]

# Known Bitcoin halving dates (used for macro crypto cycle phase context).
BTC_HALVING_DATES: List[str] = [
    "2012-11-28",
    "2016-07-09",
    "2020-05-11",
    "2024-04-20",
    "2028-04-17",  # projected approximate next halving
]

# Default cache & backtest parameters.
CACHE_DIR: str = os.environ.get("CRYPTO_ORACLE_CACHE_DIR", ".cache")
DEFAULT_FEE_PCT: float = float(os.environ.get("DEFAULT_FEE_PCT", "0.10"))
DEFAULT_SLIPPAGE_PCT: float = float(os.environ.get("DEFAULT_SLIPPAGE_PCT", "0.05"))
MIN_LONG_HOLD_DAYS: int = 365

USER_AGENT: str = "Mozilla/5.0"

TTL_MARKET_SECONDS: int = 900       # 15 min
TTL_MACRO_SECONDS: int = 3600       # 1 hour
TTL_FNG_SECONDS: int = 3600         # 1 hour
TTL_NEWS_SECONDS: int = 600         # 10 min
TTL_FX_SECONDS: int = 3600          # 1 hour
