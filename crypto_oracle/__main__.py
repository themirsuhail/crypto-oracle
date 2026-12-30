"""CLI entry point for running Crypto Oracle directly in terminal or Antigravity."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import uvicorn

from crypto_oracle.service import run_full_analysis


def _print_plan(title: str, plan, currency: str) -> None:
    print(f"\n{'=' * 68}")
    print(f"  {title}  [{plan.signal_action}]  Score: {plan.signal_score:+.1f} | Confidence: {plan.confidence_pct:.1f}%")
    print(f"{'=' * 68}")
    print(f"  Entry Window : {plan.entry_date_start} -> {plan.entry_date_end}")
    print(f"  Entry Price  : {currency} {plan.entry_price:,.4f}  (Zone: {plan.entry_zone_low:,.4f} - {plan.entry_zone_high:,.4f})")
    print(f"  Exit Window  : {plan.exit_date_start} -> {plan.exit_date_end}  (Hold: {plan.holding_days_min}-{plan.holding_days_max}d, est {plan.holding_days_expected}d)")
    print(f"  Exit Targets : Base {currency} {plan.exit_price:,.4f} | Cons {plan.exit_target_conservative:,.4f} | Bull {plan.exit_target_bull:,.4f}")
    print(f"  Stop-Loss    : {currency} {plan.stop_loss_price:,.4f}  ({plan.downside_risk_pct:+.1f}%)")
    print(f"  Expected Ret : {plan.expected_return_pct:+.1f}%  |  R:R = {plan.risk_reward_ratio:.2f}x  |  Size Cap: {plan.suggested_position_size_pct:.1f}%")
    if plan.probability_positive_pct is not None:
        print(f"  Analog Hit%  : {plan.probability_positive_pct:.1f}% positive across historical matches")
    print(f"  Geo Adjust   : {plan.geopolitical_adjustment_note}")
    print("  Backing Rationale:")
    for line in plan.rationale:
        print(f"    - {line}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="crypto-oracle", description="Accuracy-focused crypto entry/exit analyzer")
    sub = parser.add_subparsers(dest="command")

    p_analyze = sub.add_parser("analyze", help="Run full live analysis for a cryptocurrency")
    p_analyze.add_argument("symbol", help="Ticker or coin name (e.g., BTC, ETH, SOL, XRP)")
    p_analyze.add_argument("--currency", default="USD", choices=["USD", "INR", "EUR", "GBP"])
    p_analyze.add_argument("--refresh", action="store_true", help="Bypass TTL cache and fetch fresh live data")
    p_analyze.add_argument("--fee", type=float, default=0.10, help="Trading fee per side in percent")
    p_analyze.add_argument("--slippage", type=float, default=0.05, help="Slippage per side in percent")
    p_analyze.add_argument("--export", default="", help="Optional path to export full JSON report")

    p_serve = sub.add_parser("serve", help="Start the Crypto Oracle FastAPI web application")
    p_serve.add_argument("--host", default="0.0.0.0")
    p_serve.add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)

    if args.command == "serve" or args.command is None:
        host = getattr(args, "host", "0.0.0.0")
        port = getattr(args, "port", 8000)
        uvicorn.run("crypto_oracle.api:app", host=host, port=port, reload=False)
        return 0

    try:
        report = run_full_analysis(
            symbol=args.symbol,
            currency=args.currency,
            force_refresh=args.refresh,
            fee_pct=args.fee,
            slippage_pct=args.slippage,
        )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    a = report.asset
    print(f"\nCRYPTO ORACLE REPORT — {a.name} ({a.symbol})  [{report.currency}]")
    print(f"Current Price : {report.currency} {a.current_price:,.4f} | History: {a.history_start} -> {a.history_end} ({a.history_days} days)")
    print(f"ATH / Drawdown: {report.currency} {a.ath_price:,.4f} ({a.ath_date}) | {a.drawdown_from_ath_pct:+.2f}%")
    print(f"Sentiment     : {report.sentiment.composite_score:+.1f} ({report.sentiment.composite_label}) | Fear & Greed: {report.sentiment.fear_greed_current} ({report.sentiment.fear_greed_label})")
    print(f"Geopolitics   : {report.geopolitics.risk_index:.1f}/100 ({report.geopolitics.risk_tier}) | Wars {report.geopolitics.category_scores.get('war_conflict', 0):.0f} | Blockades {report.geopolitics.category_scores.get('blockade_trade', 0):.0f} | Sanctions {report.geopolitics.category_scores.get('sanctions_controls', 0):.0f}")

    _print_plan("SHORT-DURATION (TACTICAL SWING)", report.short_term_plan, report.currency)
    _print_plan("LONG-DURATION (1+ YEAR CYCLE)", report.long_term_plan, report.currency)

    st_oos = report.backtests["short_term"]["out_of_sample"]
    lt_oos = report.backtests["long_term"]["out_of_sample"]
    print(f"\nWalk-Forward Out-of-Sample Accuracy ({st_oos['start_date']} -> {st_oos['end_date']}):")
    print(f"  Short-Term: Win {st_oos['win_rate_pct']:.1f}% | Ret {st_oos['total_return_pct']:+.1f}% | Sharpe {st_oos['sharpe_ratio']:.2f} | MaxDD {st_oos['max_drawdown_pct']:.1f}%")
    print(f"  Long-Term : Win {lt_oos['win_rate_pct']:.1f}% | Ret {lt_oos['total_return_pct']:+.1f}% | Sharpe {lt_oos['sharpe_ratio']:.2f} | MaxDD {lt_oos['max_drawdown_pct']:.1f}%")
    print(f"\n{report.disclaimer}\n")

    if args.export:
        out_path = Path(args.export)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report.model_dump(), indent=2), encoding="utf-8")
        print(f"Exported JSON report to {out_path.resolve()}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
