"""FastAPI application serving the Crypto Oracle REST API and web dashboard."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any, Dict, List

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from crypto_oracle import __version__
from crypto_oracle.config import DEFAULT_FEE_PCT, DEFAULT_SLIPPAGE_PCT, POPULAR_ASSETS
from crypto_oracle.data_sources.market import search_assets
from crypto_oracle.service import run_full_analysis

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(
    title="Crypto Oracle API",
    version=__version__,
    description=(
        "Accuracy-focused cryptocurrency historical analysis, internet news sentiment, "
        "geopolitical volatility index, walk-forward backtesting, and short/long-term entry/exit planner."
    ),
)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Frontend assets not found")
    return FileResponse(str(index_file))


@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {"status": "ok", "version": __version__, "service": "crypto-oracle"}


@app.get("/api/coins")
def list_popular_coins() -> Dict[str, List[Dict[str, str]]]:
    seen = set()
    items = []
    for spec in POPULAR_ASSETS.values():
        if spec.symbol in seen or (spec.symbol == "MATIC" and "POL" in seen):
            continue
        seen.add(spec.symbol)
        items.append(
            {
                "symbol": spec.symbol,
                "name": spec.name,
                "yahoo_ticker": spec.yahoo_ticker,
            }
        )
    return {"coins": items}


@app.get("/api/search")
def search_coins(q: str = Query("", min_length=1, max_length=40)) -> Dict[str, Any]:
    return {"query": q, "results": search_assets(q)}


@app.get("/api/analyze/{symbol}")
def analyze_coin(
    symbol: str,
    currency: str = Query("USD", description="USD, INR, EUR, or GBP"),
    refresh: bool = Query(False, description="Force refresh bypassing TTL cache"),
    fee_pct: float = Query(DEFAULT_FEE_PCT, ge=0.0, le=2.0),
    slippage_pct: float = Query(DEFAULT_SLIPPAGE_PCT, ge=0.0, le=2.0),
) -> Dict[str, Any]:
    try:
        report = run_full_analysis(
            symbol=symbol,
            currency=currency,
            force_refresh=refresh,
            fee_pct=fee_pct,
            slippage_pct=slippage_pct,
        )
        return report.model_dump()
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Analysis failed: {exc}") from exc


@app.get("/api/analyze/{symbol}/trades.csv")
def export_trades_csv(
    symbol: str,
    horizon: str = Query("short_term", pattern="^(short_term|long_term)$"),
    currency: str = Query("USD"),
) -> StreamingResponse:
    try:
        report = run_full_analysis(symbol=symbol, currency=currency)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    trades = report.backtests.get(horizon, {}).get("trades", [])
    buf = io.StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=[
            "entry_date",
            "entry_price",
            "exit_date",
            "exit_price",
            "hold_days",
            "gross_return_pct",
            "net_return_pct",
            "exit_reason",
            "entry_score",
            "is_open",
        ],
    )
    writer.writeheader()
    for t in trades:
        writer.writerow(t)
    buf.seek(0)
    filename = f"{report.asset.symbol}_{horizon}_trades.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
