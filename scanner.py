"""

scanner.py  –  Codex Nifty Scanner · Live Trading Bot

Entry point referenced by 3-start_trading_bot.bat



Flow:

  1. Authenticate with mStock

  2. Load NFO master contract

  3. Enter candle-loop (fires every 5 minutes after candle close)

  4. For each symbol: fetch latest candles, compute indicators, generate signal

  5. On signal: size position, build option symbol, place order

  6. Monitor open positions on every tick (every ~5 s)

  7. Exit positions on SL / target / EOD rules

  8. Print daily P&L summary and gracefully shut down

"""



from __future__ import annotations



import signal

import sys

import time

from datetime import datetime, date, timedelta

from pathlib import Path

from typing import Optional



import pandas as pd

import pytz



sys.path.insert(0, str(Path(__file__).parent))



from config import StrategyConfig as SC, InstrumentConfig as IC, BrokerConfig

from logger_setup import get_logger

from mstock_client import MStockClient, APIError

from instruments import (

    next_expiry, build_option_symbol, select_strike, load_master,

)

from strategy import (

    StrategyType,

    Signal, Position, ExitReason,

    compute_indicators, generate_signal,

    compute_sl_targets, size_position, check_exit,

)



log = get_logger("scanner")

IST = pytz.timezone("Asia/Kolkata")



# ─────────────────────────────────────────────────────────────────────────────

# Global state

# ─────────────────────────────────────────────────────────────────────────────

_client: Optional[MStockClient] = None

_positions: list[Position] = []

_daily_trades: dict[str, int] = {}   # symbol → count today

_daily_pnl: float = 0.0

_running: bool = True

_capital: float = 0.0





def _now_ist() -> datetime:

    return datetime.now(IST)





def _time_str(t: datetime) -> str:

    return t.strftime("%H:%M")





# ─────────────────────────────────────────────────────────────────────────────

# Graceful shutdown on Ctrl-C / SIGTERM

# ─────────────────────────────────────────────────────────────────────────────

def _handle_signal(sig, frame):

    global _running

    log.warning("Shutdown signal received – closing all positions …")

    _running = False





signal.signal(signal.SIGINT,  _handle_signal)

signal.signal(signal.SIGTERM, _handle_signal)





# ─────────────────────────────────────────────────────────────────────────────

# Initialisation

# ─────────────────────────────────────────────────────────────────────────────

def initialise() -> bool:

    global _client, _capital



    log.info("=" * 60)

    log.info("  Codex Nifty Scanner – %s", date.today())

    log.info("=" * 60)



    _client = MStockClient()

    try:

        _client.authenticate()

    except Exception as exc:

        log.error("Auth failed: %s — run 1-get_mstock_token.bat first.", exc)

        return False



    # Available capital

    try:

        funds = _client.get_funds()

        _capital = (

            funds.get("equity", {}).get("available", {}).get("live_balance")

            or funds.get("available_cash")

            or funds.get("net")

            or 100_000   # fallback for paper trade

        )

        _capital = float(_capital)

        log.info("Available capital: ₹%s", f"{_capital:,.0f}")

    except APIError:

        _capital = 100_000

        log.warning("Could not fetch funds – using ₹5,00,000 (paper mode).")



    # Load instrument master

    try:

        instruments = _client.get_instruments("NFO")

        load_master(instruments)

    except APIError as exc:

        log.error("Could not load instrument master: %s", exc)

        return False



    log.info("Paper-trade mode: %s", SC.PAPER_TRADE)

    return True





# ─────────────────────────────────────────────────────────────────────────────

# Data fetching

# ─────────────────────────────────────────────────────────────────────────────

def fetch_candles(symbol: str, bars: int = 100) -> Optional[pd.DataFrame]:

    """Fetch the last *bars* 5-min candles for *symbol* from mStock."""

    now   = _now_ist()

    start = (now - timedelta(minutes=SC.CANDLE_TF_MIN * bars)).strftime("%Y-%m-%d %H:%M:%S")

    end   = now.strftime("%Y-%m-%d %H:%M:%S")



    # mStock uses different names for index instruments

    ts_map = {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK"}

    ts = ts_map.get(symbol.upper(), symbol.upper())



    try:

        raw = _client.get_historical_data("NSE", ts, "5minute", start, end)

        if not raw:

            log.warning("No candles returned for %s", symbol)

            return None



        # Normalise – mStock may return list-of-lists or list-of-dicts

        if isinstance(raw[0], list):

            # [timestamp, open, high, low, close, volume]

            df = pd.DataFrame(raw, columns=["date", "open", "high", "low", "close", "volume"])

        else:

            df = pd.DataFrame(raw)

            df.rename(columns={

                "time": "date", "o": "open", "h": "high",

                "l": "low", "c": "close", "v": "volume",

            }, inplace=True)



        for col in ["open", "high", "low", "close", "volume"]:

            df[col] = pd.to_numeric(df[col], errors="coerce")

        df.dropna(subset=["close"], inplace=True)

        df.sort_values("date", inplace=True)

        df.reset_index(drop=True, inplace=True)

        return df



    except APIError as exc:

        log.error("Failed to fetch candles for %s: %s", symbol, exc)

        return None





# ─────────────────────────────────────────────────────────────────────────────

# Order placement

# ─────────────────────────────────────────────────────────────────────────────

def _place_entry(symbol: str, sig: Signal, spot: float) -> Optional[Position]:

    global _capital



    opt_type = "CE" if sig == Signal.BUY_CE else "PE"

    expiry   = next_expiry(symbol)

    strike   = select_strike(spot, symbol, SC.STRIKE_SELECTION)



    # Adjust OTM direction

    if sig == Signal.BUY_PE and SC.STRIKE_SELECTION != "ATM":

        step   = IC.STRIKE_STEP[symbol.upper()]

        offset = {"OTM1": 1, "OTM2": 2}.get(SC.STRIKE_SELECTION, 0)

        strike = atm_strike(spot, symbol) - offset * step



    ts = build_option_symbol(symbol, expiry, strike, opt_type)



    # Fetch current premium

    try:

        premium = _client.get_ltp("NFO", ts)

    except APIError as exc:

        log.error("Could not fetch premium for %s: %s", ts, exc)

        return None



    if premium <= 0:

        log.warning("Invalid premium (%.2f) for %s – skipping.", premium, ts)

        return None



    lots     = size_position(_capital, premium, symbol)

    lot_size = IC.LOT_SIZE[symbol.upper()]

    qty      = lots * lot_size

    sl, t1, t2 = compute_sl_targets(premium)



    log.info(

        "ENTRY │ %s %s │ expiry=%s strike=%d premium=%.2f "

        "lots=%d qty=%d │ SL=%.2f T1=%.2f T2=%.2f",

        opt_type, ts, expiry, strike, premium, lots, qty, sl, t1, t2,

    )



    order_id = ""

    if SC.PAPER_TRADE:

        order_id = f"PAPER-{int(time.time())}"

        log.info("[PAPER] Simulated BUY order for %s", ts)

    else:

        try:

            order_id = _client.place_order(

                exchange="NFO",

                tradingsymbol=ts,

                transaction_type="BUY",

                quantity=qty,

                order_type="MARKET",

                product="MIS",

            )

        except APIError as exc:

            log.error("Order placement failed: %s", exc)

            return None



    pos = Position(

        strategy_type = SC.STRATEGY,

        symbol        = symbol,

        tradingsymbol = ts,

        option_type   = opt_type,

        strike        = strike,

        expiry_date   = str(expiry),

        entry_price   = premium,

        lots          = lots,

        lot_size      = lot_size,

        entry_time    = _now_ist(),

        order_id      = order_id,

        sl_price      = sl,

        target1_price = t1,

        target2_price = t2,

    )

    _positions.append(pos)

    return pos





def _exit_position(pos: Position, ltp: float, reason: ExitReason) -> None:

    global _daily_pnl, _capital



    pos.status      = "CLOSED"

    pos.exit_price  = ltp

    pos.exit_time   = _now_ist()

    pos.exit_reason = reason

    pos.pnl         = (ltp - pos.entry_price) * pos.quantity()

    _daily_pnl      += pos.pnl

    _capital        += pos.pnl   # update running capital



    log.info(

        "EXIT [%s] │ %s │ entry=%.2f exit=%.2f │ P&L=₹%.0f (%.1f%%)",

        reason.value, pos.tradingsymbol,

        pos.entry_price, ltp, pos.pnl,

        pos.pnl_pct(ltp),

    )



    if not SC.PAPER_TRADE:

        try:

            _client.place_order(

                exchange="NFO",

                tradingsymbol=pos.tradingsymbol,

                transaction_type="SELL",

                quantity=pos.quantity(),

                order_type="MARKET",

                product="MIS",

            )

        except APIError as exc:

            log.error("Exit order failed for %s: %s", pos.tradingsymbol, exc)





# ─────────────────────────────────────────────────────────────────────────────

# Position monitor (runs every ~5 seconds)

# ─────────────────────────────────────────────────────────────────────────────

def monitor_positions() -> None:

    now_str = _time_str(_now_ist())

    open_pos = [p for p in _positions if p.status == "OPEN"]



    for pos in open_pos:

        try:

            ltp = _client.get_ltp("NFO", pos.tradingsymbol)

        except APIError:

            continue



        if ltp <= 0:

            continue



        # Hard EOD exit

        if now_str >= SC.EXIT_HARD:

            _exit_position(pos, ltp, ExitReason.EOD)

            continue



        reason = check_exit(pos, ltp)

        if reason:

            _exit_position(pos, ltp, reason)





# ─────────────────────────────────────────────────────────────────────────────

# Candle-close handler (fires once per 5-min bar)

# ─────────────────────────────────────────────────────────────────────────────

def on_candle_close() -> None:

    now     = _now_ist()

    now_str = _time_str(now)



    # Gate: trading hours

    if now_str < SC.ENTRY_START or now_str > SC.ENTRY_CUTOFF:

        return



    # Gate: daily loss limit

    if _capital > 0 and (-_daily_pnl / _capital) * 100 >= SC.MAX_LOSS_PER_DAY_PCT:

        log.warning("Daily loss limit reached (%.1f%%) – no new entries.", SC.MAX_LOSS_PER_DAY_PCT)

        return



    # Gate: max simultaneous positions

    open_count = sum(1 for p in _positions if p.status == "OPEN")

    if open_count >= SC.MAX_OPEN_POSITIONS:

        return



    for symbol in IC.SYMBOLS:

        # Gate: max trades per symbol per day

        if _daily_trades.get(symbol, 0) >= SC.MAX_TRADES_PER_DAY:

            continue

        # Gate: existing open position for this symbol

        if any(p.status == "OPEN" and p.symbol == symbol for p in _positions):

            continue



        df = fetch_candles(symbol, bars=SC.EMA_TREND + 20)

        if df is None or len(df) < SC.EMA_TREND + 5:

            continue



        df  = compute_indicators(df)

        strategy_type = getattr(StrategyType, SC.STRATEGY, StrategyType.EMA_CROSSOVER)

        sig = generate_signal(df, strategy_type=strategy_type)



        if sig == Signal.HOLD:

            continue



        spot = df.iloc[-1]["close"]

        pos  = _place_entry(symbol, sig, spot)

        if pos:

            _daily_trades[symbol] = _daily_trades.get(symbol, 0) + 1

            log.info("Opened position #%d for %s today.", _daily_trades[symbol], symbol)





# ─────────────────────────────────────────────────────────────────────────────

# Daily summary

# ─────────────────────────────────────────────────────────────────────────────



def save_trades_to_excel(positions: list[Position], filename: str = "daily_trades.xlsx"):

    try:

        data = []

        for p in positions:

            if p.status == "CLOSED":

                data.append({

                    "Date": p.entry_time.date(),

                    "Symbol": p.tradingsymbol,

                    "Strategy": p.strategy_type,

                    "Entry Time": p.entry_time.strftime("%H:%M:%S"),

                    "Entry Price": p.entry_price,

                    "Exit Time": p.exit_time.strftime("%H:%M:%S") if p.exit_time else "",

                    "Exit Price": p.exit_price,

                    "P&L": p.pnl,

                    "Exit Reason": p.exit_reason.value if p.exit_reason else ""

                })

        

        if not data: return

        

        df = pd.DataFrame(data)

        file_path = Path(filename)

        

        if file_path.exists():

            existing_df = pd.read_excel(file_path)

            df = pd.concat([existing_df, df], ignore_index=True)

        

        df.to_excel(file_path, index=False)

        log.info(f"Trades saved to {filename}")

    except Exception as exc:

        log.error(f"Failed to save trades to Excel: {exc}")





def print_summary() -> None:

    print()

    print("=" * 65)

    print(f"  DAILY P&L SUMMARY  –  {date.today()}")

    print("=" * 65)

    closed = [p for p in _positions if p.status == "CLOSED"]

    if not closed:

        print("  No trades today.")

    else:

        header = f"  {'Symbol':<14} {'Type':<4} {'Strike':>7} {'Entry':>8} {'Exit':>8} {'P&L':>10} {'Reason':<14}"

        print(header)

        print("  " + "-" * (len(header) - 2))

        for p in closed:

            pnl_str = f"₹{p.pnl:>+,.0f}"

            print(

                f"  {p.tradingsymbol:<14} {p.option_type:<4} {p.strike:>7} "

                f"{p.entry_price:>8.2f} {p.exit_price:>8.2f} {pnl_str:>10} "

                f"{p.exit_reason.value if p.exit_reason else 'N/A':<14}"

            )

    print("  " + "-" * 63)

    print(f"  Net P&L for the day : ₹{_daily_pnl:>+,.2f}")

    print("=" * 65)





# ─────────────────────────────────────────────────────────────────────────────

# Main loop

# ─────────────────────────────────────────────────────────────────────────────

def main() -> int:

    if not initialise():

        return 1



    log.info("Bot started. Monitoring: %s", ", ".join(IC.SYMBOLS))

    log.info("Entry window: %s – %s  |  Hard exit: %s", SC.ENTRY_START, SC.ENTRY_CUTOFF, SC.EXIT_HARD)



    TICK_INTERVAL    = 5          # seconds between position checks

    CANDLE_INTERVAL  = SC.CANDLE_TF_MIN * 60   # seconds



    last_candle_min = -1          # track which 5-min bar we last processed



    while _running:

        now = _now_ist()



        # Market hours gate (do nothing outside 9:15 – 15:35 IST)

        market_open  = now.replace(hour=9,  minute=15, second=0, microsecond=0)

        market_close = now.replace(hour=15, minute=35, second=0, microsecond=0)



        if market_open <= now <= market_close:

            # Fire candle logic once per 5-min bar

            bar_min = (now.hour * 60 + now.minute) // SC.CANDLE_TF_MIN

            if bar_min != last_candle_min:

                last_candle_min = bar_min

                try:

                    on_candle_close()

                except Exception as exc:

                    log.exception("Error in candle handler: %s", exc)



            # Monitor open positions

            try:

                monitor_positions()

            except Exception as exc:

                log.exception("Error in position monitor: %s", exc)



        elif now > market_close:

            log.info("Market closed. Wrapping up …")

            # Force-close any lingering positions

            for pos in _positions:

                if pos.status == "OPEN":

                    try:

                        ltp = _client.get_ltp("NFO", pos.tradingsymbol)

                        _exit_position(pos, ltp, ExitReason.EOD)

                    except Exception:

                        pass

            break



        time.sleep(TICK_INTERVAL)



    print_summary()

    save_trades_to_excel(_positions)

    log.info("Bot shut down cleanly.")

    return 0





if __name__ == "__main__":

    sys.exit(main())

