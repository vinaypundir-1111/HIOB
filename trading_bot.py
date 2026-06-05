"""
trading_bot.py - Live trading engine
Runs the ORB strategy on a 3-minute schedule for selected indices.
"""

import sys
import time
import signal
import traceback
import argparse
from datetime import datetime, date, timedelta
from pathlib import Path
import pytz
import schedule

sys.path.insert(0, str(Path(__file__).parent))

import config
from mstock_api import MStockAPI
from excel_journal import TradingJournal
from logger_setup import get_logger
from strategy import ORBStrategy, ORBExitReason

import pandas as pd

log      = get_logger("trading_bot")
IST      = pytz.timezone(config.IST_TIMEZONE)
_running = True


def _shutdown(sig, frame):
    global _running
    log.warning("Shutdown signal received. Squaring off all positions...")
    _running = False


signal.signal(signal.SIGINT,  _shutdown)
signal.signal(signal.SIGTERM, _shutdown)


UNDERLYING_SYMBOLS = {
    "NIFTY":     ("NSE", "NIFTY 50"),
    "BANKNIFTY": ("NSE", "NIFTY BANK"),
    "SENSEX":    ("BSE", "SENSEX"),
    "FINNIFTY":  ("NSE", "NIFTY FIN SERVICE"),
}


def fetch_candles(api: MStockAPI, index: str, tf_min: int = 3) -> pd.DataFrame:
    exchange, symbol = UNDERLYING_SYMBOLS[index]
    today   = date.today()
    from_dt = datetime(today.year, today.month, today.day, 9, 15, 0)
    to_dt   = datetime.now(IST).replace(tzinfo=None)

    candles = api.get_candles(
        exchange=exchange, symbol=symbol,
        interval=f"{tf_min}minute",
        from_dt=from_dt, to_dt=to_dt,
    )
    if not candles:
        return pd.DataFrame()

    df = pd.DataFrame(
        candles,
        columns=["timestamp", "open", "high", "low", "close", "volume"]
    )
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df.set_index("timestamp", inplace=True)
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna()


def is_market_open() -> bool:
    from datetime import time as dtime
    now = datetime.now(IST).time()
    return dtime(9, 15) <= now <= dtime(15, 30)


def is_past_hard_exit() -> bool:
    from datetime import time as dtime
    return datetime.now(IST).time() >= dtime(15, 15)


class TradingBot:
    def __init__(self, selected_indices: list[str]):
        self.api        = MStockAPI()
        self.journal    = TradingJournal()
        self.strategies = {}
        self.last_scan_msg_time = None
        
        for index in selected_indices:
            if index in UNDERLYING_SYMBOLS:
                self.strategies[index] = ORBStrategy(
                    index=index, api=self.api, journal=self.journal
                )
        log.info(f"Strategies loaded for: {list(self.strategies.keys())}")

    def on_tick(self):
        now = datetime.now(IST)
        log.info(f"--- Tick @ {now.strftime('%H:%M:%S')} ---")

        if not is_market_open():
            log.info("Market closed. Waiting...")
            return

        if is_past_hard_exit():
            log.warning("Hard exit time 15:15 reached.")
            for strat in self.strategies.values():
                if strat.position:
                    strat._exit_position(ORBExitReason.TIME)
            return

        total_pnl = sum(s.daily_pnl for s in self.strategies.values())
        max_loss  = config.CAPITAL * config.MAX_DAILY_LOSS_PCT / 100
        if total_pnl <= -max_loss:
            log.warning(
                f"Global daily loss limit hit: Rs. {total_pnl:,.0f}. "
                "All trading halted."
            )
            return

        try:
            vix = self.api.get_vix()
        except Exception:
            vix = 0.0

        any_option_found = False
        for index, strat in self.strategies.items():
            try:
                df = fetch_candles(self.api, index, config.ORB_CANDLE_TF)
                if df.empty or len(df) < 2:
                    log.warning(f"[{index}] No candle data. Skipping.")
                    continue
                strat.on_candle(df, vix)
                if strat.position:
                    any_option_found = True
            except Exception as e:
                log.error(f"[{index}] Strategy error: {e}")
                log.debug(traceback.format_exc())

        # Scanning messages
        if not any_option_found:
            if self.last_scan_msg_time is None or (now - self.last_scan_msg_time) >= timedelta(minutes=5):
                print("The system is scanning and there is no option found yet")
                self.last_scan_msg_time = now

    def start(self):
        log.info("=" * 60)
        log.info("  MStock Trading Bot - LIVE")
        log.info(f"  Date    : {date.today().strftime('%d-%b-%Y')}")
        log.info(f"  Indices : {list(self.strategies.keys())}")
        log.info(f"  Lots    : {config.DEFAULT_LOTS}")
        log.info(f"  Capital : Rs. {config.CAPITAL:,.0f}")
        log.info(f"  MaxLoss : {config.MAX_DAILY_LOSS_PCT}% per day")
        log.info(f"  Journal : {self.journal.filepath}")
        log.info("=" * 60)
        
        print("Scanning Started ...")

        self.api.ensure_logged_in()

        for index, strat in self.strategies.items():
            try:
                exchange, symbol = UNDERLYING_SYMBOLS[index]
                quote      = self.api.get_quote(exchange, symbol)
                prev_close = float(
                    quote.get("close") or quote.get("previousClose") or 0
                )
                strat.set_prev_close(prev_close)
            except Exception as e:
                log.warning(f"[{index}] Could not fetch prev close: {e}")

        self.on_tick()
        schedule.every(config.ORB_CANDLE_TF).minutes.do(self.on_tick)

        while _running:
            schedule.run_pending()
            time.sleep(10)

        log.info("Shutting down...")
        self.api.square_off_all()
        log.info("Bot stopped.")


def parse_indices(input_str: str) -> list[str]:
    if not input_str or input_str.strip() == "5" or input_str.upper() == "ALL":
        return config.INDICES
    
    mapping = {"1": "NIFTY", "2": "BANKNIFTY", "3": "SENSEX", "4": "FINNIFTY"}
    parts = [p.strip().upper() for p in input_str.split(",")]
    results = []
    for p in parts:
        if p in mapping:
            results.append(mapping[p])
        elif p in config.INDICES:
            results.append(p)
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", default="ALL")
    args = parser.parse_args()
    
    selected = parse_indices(args.index)
    if not selected:
        print(f"Error: No valid indices selected from input: {args.index}")
        sys.exit(1)
        
    TradingBot(selected).start()


if __name__ == "__main__":
    main()
