"""Backtest ORB strategy with real MStock historical data."""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta

import numpy as np
import openpyxl
import pandas as pd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

import config
from indicators import (
    calculate_ema,
    calculate_vwap,
    candle_body_pct,
    detect_choppy,
    gap_pct,
    is_bearish,
    is_bullish,
    opening_range,
)
from logger_setup import get_logger
from mstock_api import MStockAPI

log = get_logger("backtest")

UNDERLYING_SYMBOLS = {
    "NIFTY":     ("NSE", "NIFTY 50"),
    "BANKNIFTY": ("NSE", "NIFTY BANK"),
    "SENSEX":    ("BSE", "SENSEX"),
    "FINNIFTY":  ("NSE", "NIFTY FIN SERVICE"),
}

class ORBBacktest:
    NO_TRADE_BEFORE = "09:30"
    HARD_EXIT_TIME = "15:15"
    OPTION_PREMIUM_PCT = 0.005
    DELTA_ASSUMPTION = 0.50
    THETA_DECAY_PER_BAR_PCT = float(getattr(config, "ORB_THETA_DECAY_PER_BAR_PCT", 0.75))
    PREMIUM_LOSS_MAP_PCT = 40.0
    TRAIL_ARM_PREMIUM_PCT = 20.0
    T1_PROFIT_PCT = 30.0
    T2_PROFIT_PCT = 60.0

    def __init__(self, index: str, lots: int = 1):
        self.index = index
        self.lots = lots
        self.lot_size = config.LOT_SIZES.get(index, 50)

    def run_day(self, day_df: pd.DataFrame, prev_close: float, vix: float) -> list[dict]:
        day_df = day_df.copy()
        if day_df.empty:
            return []

        day_df["vwap"] = calculate_vwap(day_df)
        day_df["ema20"] = calculate_ema(day_df["close"], 20)

        open_price = day_df.iloc[0]["open"]
        gap = gap_pct(prev_close, open_price) if prev_close else 0.0

        orb = opening_range(day_df, "09:15", "09:29")
        orb_high = orb["high"]
        orb_low = orb["low"]
        if orb_high is None:
            return []

        trades_today = 0
        daily_pnl = 0.0
        position = None
        day_trades = []

        for i, (ts, candle) in enumerate(day_df.iterrows()):
            ts_str = ts.strftime("%H:%M")

            if ts_str < self.NO_TRADE_BEFORE:
                continue

            if ts_str >= self.HARD_EXIT_TIME:
                if position:
                    bars_held = i - position["entry_bar_index"]
                    exit_premium = self._option_premium(position, candle["close"], bars_held)
                    rec = self._close_position(
                        position,
                        exit_premium,
                        "Hard Time Exit 15:15",
                        ts,
                        orb_high,
                        orb_low,
                    )
                    daily_pnl += rec["pnl"]
                    day_trades.append(rec)
                    position = None
                break

            if position:
                spot = candle["close"]
                bars_held = i - position["entry_bar_index"]
                opt_premium = self._option_premium(position, spot, bars_held)
                premium_gain_pct = (opt_premium / position["entry_premium"] - 1) * 100

                if premium_gain_pct >= self.TRAIL_ARM_PREMIUM_PCT:
                    position["trail_armed"] = True

                if not position["t1_hit"] and opt_premium >= position["entry_premium"] * (1 + self.T1_PROFIT_PCT / 100):
                    self._partial_exit(position, opt_premium, 0.50, "T1")

                if not position["t2_hit"] and opt_premium >= position["entry_premium"] * (1 + self.T2_PROFIT_PCT / 100):
                    position["t2_hit"] = True
                    rec = self._close_position(position, opt_premium, "Target Hit (T2)", ts, orb_high, orb_low)
                    daily_pnl += rec["pnl"]
                    day_trades.append(rec)
                    position = None
                    continue

                if position["direction"] == "LONG" and candle["low"] <= position["underlying_sl"]:
                    exit_premium = self._option_premium(position, position["underlying_sl"], bars_held)
                    rec = self._close_position(position, exit_premium, "Underlying SL Hit", ts, orb_high, orb_low)
                    daily_pnl += rec["pnl"]
                    day_trades.append(rec)
                    position = None
                    continue
                if position["direction"] == "SHORT" and candle["high"] >= position["underlying_sl"]:
                    exit_premium = self._option_premium(position, position["underlying_sl"], bars_held)
                    rec = self._close_position(position, exit_premium, "Underlying SL Hit", ts, orb_high, orb_low)
                    daily_pnl += rec["pnl"]
                    day_trades.append(rec)
                    position = None
                    continue

                prem_sl_trigger = position["entry_premium"] * (1 - config.ORB_PREMIUM_SL_PCT / 100)
                if opt_premium <= prem_sl_trigger:
                    rec = self._close_position(position, opt_premium, "Premium SL Hit", ts, orb_high, orb_low)
                    daily_pnl += rec["pnl"]
                    day_trades.append(rec)
                    position = None
                    continue

                if position["trail_armed"]:
                    last_n = day_df.iloc[max(0, i - config.ORB_TRAIL_CANDLES): i + 1]
                    if position["direction"] == "LONG":
                        new_trail = last_n["low"].min()
                        if new_trail > position["trailing_sl"]:
                            position["trailing_sl"] = new_trail
                        if candle["low"] <= position["trailing_sl"] and position["trailing_sl"] > position["underlying_sl"]:
                            exit_premium = self._option_premium(position, position["trailing_sl"], bars_held)
                            rec = self._close_position(position, exit_premium, "Trailing SL Hit", ts, orb_high, orb_low)
                            daily_pnl += rec["pnl"]
                            day_trades.append(rec)
                            position = None
                            continue
                    else:
                        new_trail = last_n["high"].max()
                        if new_trail < position["trailing_sl"]:
                            position["trailing_sl"] = new_trail
                        if candle["high"] >= position["trailing_sl"] and position["trailing_sl"] < position["underlying_sl"]:
                            exit_premium = self._option_premium(position, position["trailing_sl"], bars_held)
                            rec = self._close_position(position, exit_premium, "Trailing SL Hit", ts, orb_high, orb_low)
                            daily_pnl += rec["pnl"]
                            day_trades.append(rec)
                            position = None
                            continue

                continue

            if trades_today >= config.MAX_TRADES_PER_DAY:
                continue
            max_loss = config.CAPITAL * config.MAX_DAILY_LOSS_PCT / 100
            if daily_pnl <= -max_loss:
                break
            if gap > config.ORB_GAP_THRESHOLD and ts_str < "10:00":
                continue
            recent = day_df.iloc[max(0, i - 5): i + 1]
            if detect_choppy(recent):
                continue

            vwap = candle["vwap"]
            ema20 = candle["ema20"]
            close = candle["close"]

            direction = None
            opt_type = None
            if (
                close > vwap
                and close > ema20
                and candle["high"] > orb_high
                and close > orb_high
                and is_bullish(candle)
                and candle_body_pct(candle) > config.ORB_BODY_PCT
            ):
                direction = "LONG"
                opt_type = "CE"
            elif (
                close < vwap
                and close < ema20
                and candle["low"] < orb_low
                and close < orb_low
                and is_bearish(candle)
                and candle_body_pct(candle) > config.ORB_BODY_PCT
            ):
                direction = "SHORT"
                opt_type = "PE"

            if direction:
                entry_premium = self._entry_option_premium(close)
                position = {
                    "direction": direction,
                    "entry_time": ts,
                    "entry_spot": close,
                    "entry_premium": entry_premium,
                    "strike": self._atm_strike(close),
                    "opt_type": opt_type,
                    "underlying_sl": self._map_underlying_sl(close, entry_premium, direction),
                    "trailing_sl": self._map_underlying_sl(close, entry_premium, direction),
                    "vwap": vwap,
                    "ema20": ema20,
                    "vix": vix,
                    "entry_bar_index": i,
                    "trail_armed": False,
                    "t1_hit": False,
                    "t2_hit": False,
                    "remaining_fraction": 1.0,
                    "realized_pnl": 0.0,
                }
                trades_today += 1

        return day_trades

    def _entry_option_premium(self, spot: float) -> float:
        return round(max(spot * self.OPTION_PREMIUM_PCT, 0.05), 2)

    def _option_premium(self, position: dict, spot: float, bars_held: int) -> float:
        direction_sign = 1 if position["direction"] == "LONG" else -1
        delta_move = direction_sign * self.DELTA_ASSUMPTION * (spot - position["entry_spot"])
        base = max(position["entry_premium"] + delta_move, 0.05)
        decay = (1 - self.THETA_DECAY_PER_BAR_PCT / 100) ** max(bars_held, 0)
        decay = max(decay, 0.2)
        return round(base * decay, 2)

    def _map_underlying_sl(self, entry_spot: float, entry_premium: float, direction: str) -> float:
        premium_loss = entry_premium * (self.PREMIUM_LOSS_MAP_PCT / 100)
        underlying_move = premium_loss / max(self.DELTA_ASSUMPTION, 0.05)
        return entry_spot - underlying_move if direction == "LONG" else entry_spot + underlying_move

    def _partial_exit(self, position: dict, exit_premium: float, fraction: float, leg: str):
        exit_fraction = min(fraction, position["remaining_fraction"])
        if exit_fraction <= 0:
            return
        pnl = self._calc_pnl(position, exit_premium, exit_fraction)
        position["realized_pnl"] += pnl
        position["remaining_fraction"] = max(position["remaining_fraction"] - exit_fraction, 0.0)
        if leg == "T1":
            position["t1_hit"] = True

    def _close_position(self, position: dict, exit_premium: float, reason: str, exit_ts, orb_high, orb_low) -> dict:
        remaining_fraction = position["remaining_fraction"]
        final_leg_pnl = self._calc_pnl(position, exit_premium, remaining_fraction)
        total_pnl = position["realized_pnl"] + final_leg_pnl
        return {
            "index": self.index,
            "direction": position["direction"],
            "entry_time": position["entry_time"],
            "exit_time": exit_ts,
            "entry_spot": position["entry_spot"],
            "strike": position["strike"],
            "opt_type": position["opt_type"],
            "entry_premium": round(position["entry_premium"], 2),
            "exit_premium": round(exit_premium, 2),
            "exit_reason": reason,
            "lots": self.lots,
            "pnl": round(total_pnl, 2),
            "realized_pnl": round(position["realized_pnl"], 2),
            "final_leg_pnl": round(final_leg_pnl, 2),
            "t1_hit": position["t1_hit"],
            "t2_hit": position["t2_hit"],
            "vix": position.get("vix", 0),
            "orb_high": round(orb_high, 2),
            "orb_low": round(orb_low, 2),
        }

    def _atm_strike(self, spot: float) -> int:
        iv = config.STRIKE_INTERVALS.get(self.index, 50)
        return round(spot / iv) * iv

    def _calc_pnl(self, position: dict, exit_premium: float, fraction: float) -> float:
        if fraction <= 0:
            return 0.0
        qty = self.lot_size * self.lots * fraction
        return (exit_premium - position["entry_premium"]) * qty


def write_excel_report(all_trades: list[dict], from_date: date, to_date: date, indices: list[str]):
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = config.BACKTEST_DIR / f"backtest_{ts}.xlsx"
    wb = openpyxl.Workbook()

    HEADER_FILL = PatternFill("solid", fgColor="1F3864")
    PROFIT_FILL = PatternFill("solid", fgColor="E2EFDA")
    LOSS_FILL = PatternFill("solid", fgColor="FCE4D6")
    ALT_FILL = PatternFill("solid", fgColor="DAEEF3")
    THIN = Side(style="thin", color="BBBBBB")
    BDR = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

    def hdr_style(cell):
        cell.font = Font(bold=True, color="FFFFFF", size=10)
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = BDR

    ws = wb.active
    ws.title = "Trades"
    cols = [
        "Date", "Index", "Direction", "Strike", "Type", "Entry Time", "Exit Time",
        "Entry Spot", "Entry Premium", "Exit Premium", "Lots", "P&L", "Exit Reason",
        "T1 Hit", "T2 Hit", "Realized PnL", "Final Leg PnL", "VIX", "ORB High", "ORB Low",
    ]
    for ci, col in enumerate(cols, 1):
        hdr_style(ws.cell(1, ci, col))
    ws.freeze_panes = "A2"

    widths = [12, 12, 10, 10, 6, 10, 10, 12, 14, 14, 6, 12, 20, 8, 8, 14, 14, 8, 10, 10]
    for ci, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(ci)].width = w

    for ri, t in enumerate(all_trades, 2):
        alt = ri % 2 == 0
        values = [
            t["entry_time"].strftime("%d-%b-%Y"),
            t["index"], t["direction"], t["strike"], t["opt_type"],
            t["entry_time"].strftime("%H:%M"), t["exit_time"].strftime("%H:%M"),
            t["entry_spot"], t["entry_premium"], t["exit_premium"], t["lots"], t["pnl"],
            t["exit_reason"], str(t["t1_hit"]), str(t["t2_hit"]), t["realized_pnl"],
            t["final_leg_pnl"], t["vix"], t["orb_high"], t["orb_low"],
        ]
        for ci, val in enumerate(values, 1):
            c = ws.cell(ri, ci, val)
            c.alignment = Alignment(horizontal="center")
            c.border = BDR
            c.font = Font(size=9)
            if ci == 12:
                c.fill = PROFIT_FILL if t["pnl"] >= 0 else LOSS_FILL
                c.font = Font(size=9, bold=True)
            elif alt:
                c.fill = ALT_FILL

    ws2 = wb.create_sheet("Summary")
    df_t = pd.DataFrame(all_trades)
    total_pnl = df_t["pnl"].sum() if not df_t.empty else 0.0
    winners = df_t[df_t["pnl"] > 0] if not df_t.empty else pd.DataFrame()
    win_rate = (len(winners) / len(df_t) * 100) if len(df_t) else 0

    summary = [
        ("Backtest Period", f"{from_date.strftime('%d-%m-%Y')} -> {to_date.strftime('%d-%m-%Y')}"),
        ("Indices Tested", ", ".join(indices)),
        ("Total Trades", len(df_t)),
        ("Total PnL", f"{total_pnl:,.2f}"),
        ("Win Rate", f"{win_rate:.1f}%"),
        ("T1 Hit Rate", f"{(df_t['t1_hit'].mean() * 100):.1f}%" if len(df_t) else "0%"),
    ]
    for i, (k, v) in enumerate(summary, 1):
        ws2.cell(i, 1, k)
        ws2.cell(i, 2, v)

    wb.save(out_path)
    log.info("Backtest report saved: %s", out_path)
    return out_path


def parse_args():
    parser = argparse.ArgumentParser(description="Backtest ORB strategy on historical data.")
    parser.add_argument("--from", dest="from_date", required=True, help="Start date DD-MM-YYYY")
    parser.add_argument("--to", dest="to_date", required=True, help="End date DD-MM-YYYY")
    parser.add_argument("--index", default=None, help="Indices to test (comma separated or 'ALL')")
    parser.add_argument("--lots", type=int, default=config.DEFAULT_LOTS, help="Lots per trade")
    return parser.parse_args()


def fetch_historical_data(api: MStockAPI, index: str, from_date: date, to_date: date) -> dict[date, pd.DataFrame]:
    log.info("[%s] Fetching real historical data from MStock...", index)
    exchange, symbol = UNDERLYING_SYMBOLS[index]
    
    # MStock historical API might have limits on range, so we fetch day by day if needed
    # or fetch the whole range if supported. Let's try the whole range first.
    from_dt = datetime.combine(from_date, datetime.min.time()).replace(hour=9, minute=15)
    to_dt = datetime.combine(to_date, datetime.min.time()).replace(hour=15, minute=30)
    
    try:
        candles = api.get_candles(
            exchange=exchange,
            symbol=symbol,
            interval=f"{config.ORB_CANDLE_TF}minute",
            from_dt=from_dt,
            to_dt=to_dt
        )
        
        if not candles:
            log.warning("[%s] No historical data returned for the period.", index)
            return {}
            
        df = pd.DataFrame(
            candles,
            columns=["timestamp", "open", "high", "low", "close", "volume"]
        )
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df.set_index("timestamp", inplace=True)
        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        df = df.dropna()
        
        return {d: g for d, g in df.groupby(df.index.date)}
    except Exception as e:
        log.error("[%s] Failed to fetch historical data: %s", index, e)
        return {}


def main():
    args = parse_args()

    try:
        from_date = datetime.strptime(args.from_date, "%d-%m-%Y").date()
        to_date = datetime.strptime(args.to_date, "%d-%m-%Y").date()
    except ValueError:
        log.error("Invalid date format. Use DD-MM-YYYY.")
        sys.exit(1)

    # Handle index selection
    mapping = {"1": "NIFTY", "2": "BANKNIFTY", "3": "SENSEX", "4": "FINNIFTY"}
    if not args.index or args.index.upper() == "ALL" or args.index == "5":
        indices = config.INDICES
    else:
        parts = [p.strip().upper() for p in args.index.split(",")]
        indices = []
        for p in parts:
            if p in mapping:
                indices.append(mapping[p])
            elif p in config.INDICES:
                indices.append(p)
            elif p == "5":
                indices = config.INDICES
                break
        
    lots = args.lots

    api = MStockAPI()
    api.ensure_logged_in()

    all_trades = []
    for index in indices:
        if index not in UNDERLYING_SYMBOLS:
            log.warning("Index %s not supported. Skipping.", index)
            continue
            
        daily_data = fetch_historical_data(api, index, from_date, to_date)
        if not daily_data:
            continue
            
        engine = ORBBacktest(index=index, lots=lots)
        prev_close = None
        
        # To get prev_close for the first day, we might need one day prior
        # For simplicity in backtest, we'll use the first candle's open if prev_close is None
        
        for d in sorted(daily_data.keys()):
            df = daily_data[d]
            if df.empty:
                continue
                
            # Fetch VIX for the day (using a constant or fetching if possible)
            # Real historical VIX would be better, but for now using 15.0 as baseline
            trades = engine.run_day(df, prev_close or df.iloc[0]["open"], vix=15.0)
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
