"""FastAPI endpoint integration tests (mocked data sources for deterministic CI)."""

import datetime as dt
from unittest.mock import patch

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from crypto_oracle.api import app
from crypto_oracle.models import SourceStatus


def _mock_bundle():
    rng = np.random.default_rng(99)
    n = 900
    dates = pd.date_range("2024-01-01", periods=n, freq="D").strftime("%Y-%m-%d")
    close = 40000.0 * np.exp(np.cumsum(rng.normal(0.0008, 0.025, size=n)))
    df = pd.DataFrame(
        {
            "date": dates,
            "open": close * 0.996,
            "high": close * 1.02,
            "low": close * 0.98,
            "close": close,
            "volume": rng.uniform(1e9, 3e9, size=n),
        }
    )
    fng = pd.DataFrame({"date": dates, "fng_value": rng.integers(15, 85, size=n), "fng_label": ["Neutral"] * n})
    macro = {"vix": pd.DataFrame({"date": dates, "close": rng.uniform(14, 30, size=n)})}
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    crypto_news = [{"title": "Bitcoin adoption rises", "description": "Institutional inflows", "url": "https://ex/1", "source": "Test", "published_at": now_iso, "scope": "coin"}]
    geo_news = [{"title": "Sanctions announced on shipping", "description": "Blockade fears", "url": "https://ex/2", "source": "Test", "published_at": now_iso, "scope": "geopolitics", "geo_hint": "sanctions_controls"}]
    status_ok = SourceStatus(name="Mock", status="LIVE", record_count=n)
    return df, fng, macro, crypto_news, geo_news, status_ok


def test_health_and_coins_and_index():
    client = TestClient(app)
    assert client.get("/api/health").status_code == 200
    coins = client.get("/api/coins").json()["coins"]
    assert any(c["symbol"] == "BTC" for c in coins)
    idx = client.get("/")
    assert idx.status_code == 200
    assert "Crypto Oracle" in idx.text


def test_analyze_and_csv_export():
    df, fng, macro, cnews, gnews, st = _mock_bundle()
    with (
        patch("crypto_oracle.service.fetch_ohlcv_history", return_value=(df, {"market_cap_usd": 1e12}, [st])),
        patch("crypto_oracle.service.fetch_macro_series", return_value=(macro, st)),
        patch("crypto_oracle.service.fetch_fear_and_greed_history", return_value=(fng, st)),
        patch("crypto_oracle.service.fetch_news_and_geopolitics", return_value=(cnews, gnews, [st])),
        patch("crypto_oracle.service.fetch_fx_rate", return_value=(93.5, st)),
    ):
        client = TestClient(app)
        resp = client.get("/api/analyze/BTC?currency=INR")
        assert resp.status_code == 200
        body = resp.json()
        assert body["asset"]["symbol"] == "BTC"
        assert body["currency"] == "INR"
        assert body["long_term_plan"]["holding_days_min"] >= 365
        assert body["geopolitics"]["risk_index"] >= 0
        assert len(body["chart_series"]) > 50

        csv_resp = client.get("/api/analyze/BTC/trades.csv?horizon=long_term&currency=USD")
        assert csv_resp.status_code == 200
        assert "entry_date,entry_price,exit_date" in csv_resp.text
