"""Run ORB backtest across multiple indices using shared execution model."""

from __future__ import annotations

import argparse
from datetime import date

import config
from backtest_strategy import ORBBacktest, load_sample_data, write_excel_report
from logger_setup import get_logger

log = get_logger("multi_backtest")


def parse_args():
    parser = argparse.ArgumentParser(description="Multi-index ORB backtest")
    parser.add_argument("--from", dest="from_date", required=True, help="Start date YYYY-MM-DD")
    parser.add_argument("--to", dest="to_date", required=True, help="End date YYYY-MM-DD")
    parser.add_argument(
        "--indices",
        default=",".join(config.INDICES),
        help="Comma-separated indices (e.g. NIFTY,BANKNIFTY)",
    )
    parser.add_argument("--lots", type=int, default=config.DEFAULT_LOTS, help="Lots per trade")
    return parser.parse_args()


def main():
    args = parse_args()
    from_date = date.fromisoformat(args.from_date)
    to_date = date.fromisoformat(args.to_date)
    indices = [x.strip().upper() for x in args.indices.split(",") if x.strip()]

    all_trades = []
    for index in indices:
        if index not in config.INDICES:
            log.warning("Skipping unsupported index: %s", index)
            continue

        daily_data = load_sample_data(index, from_date, to_date)
        engine = ORBBacktest(index=index, lots=args.lots)
        prev_close = None

        for d in sorted(daily_data.keys()):
            if d < from_date or d > to_date:
                continue
            df = daily_data[d]
            trades = engine.run_day(df, prev_close or 0, vix=15.0)
            all_trades.extend(trades)
            prev_close = float(df.iloc[-1]["close"])

    if not all_trades:
        log.warning("No trades generated.")
        return

    total_pnl = sum(t["pnl"] for t in all_trades)
    log.info("Total Trades: %d | Total PnL: %.2f", len(all_trades), total_pnl)
    report = write_excel_report(all_trades, from_date, to_date, indices)
    log.info("Report: %s", report)


if __name__ == "__main__":
    main()
