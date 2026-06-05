"""

strategy.py  –  Codex Nifty Scanner · Option Buying Strategy Engine



STRATEGY OVERVIEW

─────────────────

Instruments : NIFTY & BANKNIFTY weekly options (CE or PE)

Timeframe   : 5-minute candles

Capital risk : 2 % of account per trade



Entry Logic (BULLISH → Buy CE)

──────────────────────────────

1. EMA(9) crosses above EMA(21) on the 5-min chart           [trend flip]

2. Price is above EMA(50)                                      [macro bias]

3. RSI(14) is between 55 and 75                                [momentum]

4. Current candle volume ≥ 1.5× 20-bar average volume         [participation]

5. Previous candle is a bullish candle (close > open)          [confirmation]



Entry Logic (BEARISH → Buy PE)

──────────────────────────────

Same conditions mirrored: EMA(9) crosses below EMA(21),

price below EMA(50), RSI between 25 and 45.



Exit Logic

──────────

• Stop-loss   : premium falls 40 % from entry

• Target 1    : 60 % profit  → trail SL to breakeven

• Target 2    : 100 % profit → trail SL to +40 %

• Hard exit   : 15:15 IST

• Max loss/day: 3 % of capital → halt all trading



Position Sizing

───────────────

lots = floor( (capital × risk_pct/100) / (premium × lot_size × sl_pct/100) )

"""



from __future__ import annotations



from dataclasses import dataclass, field

from datetime import datetime, time as dtime

from enum import Enum

from typing import Optional, Any



import numpy as np
import pandas as pd
import pytz

import config
try:
    from config import StrategyConfig as SC, InstrumentConfig as IC
except ImportError:
    from config import StrategyConfig as SC

    class IC:
        LOT_SIZE = getattr(config, "LOT_SIZES", {})
from indicators import (
    calculate_vwap,
    calculate_ema,
    candle_body_pct,
    is_bullish,
    is_bearish,
    opening_range,
    gap_pct,
    has_resistance_nearby,
    detect_choppy,
    vwap_is_flat,
)

from logger_setup import get_logger



log = get_logger("strategy")





# ─────────────────────────────────────────────────────────────────────────────

# Types

# ─────────────────────────────────────────────────────────────────────────────





class StrategyType(Enum):

    EMA_CROSSOVER = "EMA_CROSSOVER"

    ORB           = "ORB"

    GAP_PLAY      = "GAP_PLAY"

    EMA_PULLBACK  = "EMA_PULLBACK"

    VWAP_REVERSAL = "VWAP_REVERSAL"

    EOD_MOMENTUM  = "EOD_MOMENTUM"





class Signal(Enum):

    BUY_CE = "BUY_CE"

    BUY_PE = "BUY_PE"

    HOLD   = "HOLD"





class ExitReason(Enum):

    STOP_LOSS    = "STOP_LOSS"

    TARGET_1     = "TARGET_1"

    TARGET_2     = "TARGET_2"

    TRAIL        = "TRAIL"

    EOD          = "EOD"

    DAILY_LOSS   = "DAILY_LOSS"

    MANUAL       = "MANUAL"





@dataclass

class Position:

    symbol:          str           # underlying e.g. "NIFTY"

    tradingsymbol:   str           # full option symbol

    option_type:     str

    strike:          int

    expiry_date:     str

    entry_price:     float         # premium paid per unit

    lots:            int

    lot_size:        int

    entry_time:      datetime
    strategy_type:   str = 'EMA_CROSSOVER'

    order_id:        str = ""

    sl_price:        float = 0.0   # current SL level

    target1_price:   float = 0.0

    target2_price:   float = 0.0

    trailing:        bool = False  # True after T1 hit

    status:          str = "OPEN"  # OPEN | CLOSED

    exit_price:      float = 0.0

    exit_time:       Optional[datetime] = None

    exit_reason:     Optional[ExitReason] = None

    pnl:             float = 0.0



    def quantity(self) -> int:

        return self.lots * self.lot_size



    def current_pnl(self, ltp: float) -> float:

        return (ltp - self.entry_price) * self.quantity()



    def pnl_pct(self, ltp: float) -> float:

        return ((ltp - self.entry_price) / self.entry_price) * 100





# ─────────────────────────────────────────────────────────────────────────────

# Indicator calculations (stateless, operate on DataFrames)

# ─────────────────────────────────────────────────────────────────────────────



def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:

    """

    Add EMA, RSI, and volume-average columns to a candle DataFrame.

    Input columns expected: open, high, low, close, volume

    """

    df = df.copy()

    c = df["close"]



    df["ema_fast"]  = c.ewm(span=SC.EMA_FAST,  adjust=False).mean()

    df["ema_slow"]  = c.ewm(span=SC.EMA_SLOW,  adjust=False).mean()

    df["ema_trend"] = c.ewm(span=SC.EMA_TREND, adjust=False).mean()



    # RSI

    delta  = c.diff()

    gain   = delta.clip(lower=0)

    loss   = (-delta).clip(lower=0)

    avg_g  = gain.ewm(com=SC.RSI_PERIOD - 1, adjust=False).mean()

    avg_l  = loss.ewm(com=SC.RSI_PERIOD - 1, adjust=False).mean()

    rs     = avg_g / avg_l.replace(0, np.nan)

    df["rsi"] = 100 - (100 / (1 + rs))

    df["rsi"] = df["rsi"].fillna(50)



    # Volume average

    df["vol_avg"] = df["volume"].rolling(20).mean()



    # EMA crossover flags

    df["cross_up"]   = (df["ema_fast"] > df["ema_slow"]) & (df["ema_fast"].shift(1) <= df["ema_slow"].shift(1))

    df["cross_down"] = (df["ema_fast"] < df["ema_slow"]) & (df["ema_fast"].shift(1) >= df["ema_slow"].shift(1))



    

    # VWAP

    df["vwap"] = (df["volume"] * (df["high"] + df["low"] + df["close"]) / 3).cumsum() / df["volume"].cumsum()

    

    # Opening Range (9:15 - 9:30)

    df["date_dt"] = pd.to_datetime(df["date"])

    df["time"] = df["date_dt"].dt.time

    

    # Get high/low of first 15 mins

    day_groups = df.groupby(df["date_dt"].dt.date)

    def get_orb(group):

        orb_period = group[group["time"] < datetime.strptime("09:30", "%H:%M").time()]

        if not orb_period.empty:

            group["orb_high"] = orb_period["high"].max()

            group["orb_low"] = orb_period["low"].min()

        else:

            group["orb_high"] = np.nan

            group["orb_low"] = np.nan

        return group

    

    df = day_groups.apply(get_orb)

    if isinstance(df.index, pd.MultiIndex):

        df = df.reset_index(level=0, drop=True)



    return df







def check_orb(df: pd.DataFrame) -> Signal:

    last = df.iloc[-1]

    prev = df.iloc[-2]

    if last["time"] < datetime.strptime("09:30", "%H:%M").time():

        return Signal.HOLD

    if prev["close"] <= last["orb_high"] < last["close"]:

        return Signal.BUY_CE

    if prev["close"] >= last["orb_low"] > last["close"]:

        return Signal.BUY_PE

    return Signal.HOLD



def check_gap_play(df: pd.DataFrame) -> Signal:

    day_groups = df.groupby(df["date_dt"].dt.date)

    dates = sorted(day_groups.groups.keys())

    if len(dates) < 2: return Signal.HOLD

    prev_day = day_groups.get_group(dates[-2])

    today = day_groups.get_group(dates[-1])

    if today.empty or prev_day.empty: return Signal.HOLD

    

    prev_close = prev_day.iloc[-1]["close"]

    today_open = today.iloc[0]["open"]

    gap_pct = (today_open - prev_close) / prev_close * 100

    

    last = df.iloc[-1]

    # Gap up buy on break of first 5 min high

    if gap_pct > 0.5 and last["close"] > today.iloc[0]["high"]:

        return Signal.BUY_CE

    # Gap down buy on break of first 5 min low

    if gap_pct < -0.5 and last["close"] < today.iloc[0]["low"]:

        return Signal.BUY_PE

    return Signal.HOLD



def check_ema_pullback(df: pd.DataFrame) -> Signal:

    last = df.iloc[-1]

    # Price pulls back to EMA 9 and bounces

    if last["ema_fast"] > last["ema_slow"] and last["low"] <= last["ema_fast"] and last["close"] > last["ema_fast"]:

        return Signal.BUY_CE

    if last["ema_fast"] < last["ema_slow"] and last["high"] >= last["ema_fast"] and last["close"] < last["ema_fast"]:

        return Signal.BUY_PE

    return Signal.HOLD



def check_vwap_reversal(df: pd.DataFrame) -> Signal:

    last = df.iloc[-1]

    prev = df.iloc[-2]

    # Reversal from VWAP

    if prev["close"] < last["vwap"] and last["close"] > last["vwap"]:

        return Signal.BUY_CE

    if prev["close"] > last["vwap"] and last["close"] < last["vwap"]:

        return Signal.BUY_PE

    return Signal.HOLD



def check_eod_momentum(df: pd.DataFrame) -> Signal:

    last = df.iloc[-1]

    if last["time"] < datetime.strptime("14:30", "%H:%M").time():

        return Signal.HOLD

    if last["close"] > last["ema_fast"] > last["ema_slow"]:

        return Signal.BUY_CE

    if last["close"] < last["ema_fast"] < last["ema_slow"]:

        return Signal.BUY_PE

    return Signal.HOLD







def generate_signal(df: pd.DataFrame, strategy_type: StrategyType = StrategyType.EMA_CROSSOVER) -> Signal:

    """

    Evaluate the *last completed candle* of *df* (already has indicators).

    Returns Signal enum value.

    """

    if len(df) < SC.EMA_TREND + 5:

        return Signal.HOLD



    if strategy_type == StrategyType.ORB:

        return check_orb(df)

    elif strategy_type == StrategyType.GAP_PLAY:

        return check_gap_play(df)

    elif strategy_type == StrategyType.EMA_PULLBACK:

        return check_ema_pullback(df)

    elif strategy_type == StrategyType.VWAP_REVERSAL:

        return check_vwap_reversal(df)

    elif strategy_type == StrategyType.EOD_MOMENTUM:

        return check_eod_momentum(df)

    

    # EMA_CROSSOVER (Original Logic)

    last  = df.iloc[-1]

    prev  = df.iloc[-2]



    bullish_candle = prev["close"] > prev["open"]

    bearish_candle = prev["close"] < prev["open"]

    vol_ok         = last["volume"] >= last["vol_avg"] * SC.VOLUME_MULTIPLIER



    if (

        last["cross_up"]

        and last["close"] > last["ema_trend"]

        and SC.RSI_BULL_MIN <= last["rsi"] <= SC.RSI_BULL_MAX

        and vol_ok

        and bullish_candle

    ):

        log.info(

            "SIGNAL BUY_CE | EMA-cross-up RSI=%.1f vol=%.0f avg=%.0f",

            last["rsi"], last["volume"], last["vol_avg"],

        )

        return Signal.BUY_CE



    if (

        last["cross_down"]

        and last["close"] < last["ema_trend"]

        and SC.RSI_BEAR_MIN <= last["rsi"] <= SC.RSI_BEAR_MAX

        and vol_ok

        and bearish_candle

    ):

        log.info(

            "SIGNAL BUY_PE | EMA-cross-down RSI=%.1f vol=%.0f avg=%.0f",

            last["rsi"], last["volume"], last["vol_avg"],

        )

        return Signal.BUY_PE



    return Signal.HOLD






# ─────────────────────────────────────────────────────────────────────────────

# Risk / position-sizing helpers

# ─────────────────────────────────────────────────────────────────────────────



def compute_sl_targets(entry_price: float) -> tuple[float, float, float]:

    """Return (sl_price, target1_price, target2_price)."""

    sl = entry_price * (1 - SC.SL_PCT / 100)

    t1 = entry_price * (1 + SC.TARGET1_PCT / 100)

    t2 = entry_price * (1 + SC.TARGET2_PCT / 100)

    return round(sl, 2), round(t1, 2), round(t2, 2)





def size_position(capital: float, premium: float, symbol: str) -> int:

    """

    Calculate number of lots to buy.

    Risk per trade = capital × RISK_PCT_PER_TRADE / 100

    Max loss on one lot = premium × lot_size × SL_PCT / 100

    """

    risk_amount = capital * SC.RISK_PCT_PER_TRADE / 100

    lot_size    = IC.LOT_SIZE[symbol.upper()]

    loss_per_lot = premium * lot_size * SC.SL_PCT / 100

    if loss_per_lot <= 0:

        return 1

    lots = int(risk_amount / loss_per_lot)

    return max(lots, 1)





# ─────────────────────────────────────────────────────────────────────────────

# Position monitor – called on every LTP tick

# ─────────────────────────────────────────────────────────────────────────────



def check_exit(pos: Position, ltp: float) -> Optional[ExitReason]:

    """

    Returns an ExitReason if the position should be exited, else None.

    Also mutates pos.sl_price to reflect trailing.

    """

    pct = pos.pnl_pct(ltp)



    # Stop-loss

    if ltp <= pos.sl_price:

        return ExitReason.STOP_LOSS



    # Target 2 hit

    if ltp >= pos.target2_price:

        # Trail SL to +40 % of entry

        trail_sl = pos.entry_price * (1 + 40 / 100)

        if ltp <= trail_sl:

            return ExitReason.TARGET_2

        pos.sl_price = max(pos.sl_price, trail_sl)

        pos.trailing = True



    # Target 1 hit → move SL to breakeven

    elif ltp >= pos.target1_price:

        pos.sl_price = max(pos.sl_price, pos.entry_price)   # breakeven trail

        pos.trailing = True

        log.debug("T1 hit for %s – SL moved to entry %.2f", pos.tradingsymbol, pos.entry_price)



    return None  # no exit yet


class ORBSignal(Enum):
    NONE = "NONE"
    LONG = "LONG_CALL"
    SHORT = "LONG_PUT"


class ORBExitReason(Enum):
    SL = "Underlying SL Hit"
    PREMIUM_SL = "Premium SL Hit"
    TRAIL_SL = "Trailing SL Hit"
    TARGET_1 = "Target 1 Partial Exit"
    TARGET_2 = "Target 2 Final Exit"
    TIME = "Hard Time Exit 15:15"
    MANUAL = "Manual Exit"


@dataclass
class ORBPosition:
    index: str
    direction: str
    option_symbol: str
    option_type: str
    strike: int
    expiry: str
    entry_premium: float
    current_premium: float = 0.0
    entry_spot: float = 0.0
    underlying_sl: float = 0.0
    trailing_sl: float = 0.0
    lots: int = 1
    entry_time: Any = None
    vwap_at_entry: float = 0.0
    ema20_at_entry: float = 0.0
    vix_at_entry: float = 0.0
    orb_high: float = 0.0
    orb_low: float = 0.0
    notes: str = ""
    t1_hit: bool = False
    t2_hit: bool = False
    trail_armed: bool = False
    closed_lots: float = 0.0
    realized_pnl: float = 0.0

    @property
    def remaining_lots(self) -> float:
        return max(self.lots - self.closed_lots, 0.0)


class ORBStrategy:
    NO_TRADE_BEFORE = dtime(9, 30)
    HARD_EXIT_TIME = dtime(15, 15)
    PREMIUM_LOSS_MAP_PCT = 40.0
    TRAIL_ARM_PREMIUM_PCT = 20.0
    T1_PROFIT_PCT = 30.0
    T2_PROFIT_PCT = 60.0
    DELTA_ASSUMPTION = 0.50

    def __init__(self, index: str, api, journal):
        self.index = index
        self.api = api
        self.journal = journal
        self.position: Optional[ORBPosition] = None
        self.trades_today = 0
        self.daily_pnl = 0.0
        self.orb_high = None
        self.orb_low = None
        self.prev_close = None
        self.ist = pytz.timezone(config.IST_TIMEZONE)

    def on_candle(self, df: pd.DataFrame, vix: float):
        now = datetime.now(self.ist).time()
        candle = df.iloc[-1]

        df = df.copy()
        df["vwap"] = calculate_vwap(df)
        df["ema20"] = calculate_ema(df["close"], 20)
        vwap = df["vwap"].iloc[-1]
        ema20 = df["ema20"].iloc[-1]

        if self.orb_high is None:
            orb = opening_range(df, "09:15", "09:29")
            if orb["high"] is not None:
                self.orb_high = orb["high"]
                self.orb_low = orb["low"]
                log.info("[%s] ORB set High=%.2f Low=%.2f", self.index, self.orb_high, self.orb_low)

        if now >= self.HARD_EXIT_TIME:
            if self.position:
                self._exit_position(ORBExitReason.TIME)
            return

        if self.position:
            self._manage_position(candle, df)
            return

        if now < self.NO_TRADE_BEFORE:
            return
        if self.trades_today >= config.MAX_TRADES_PER_DAY:
            return
        max_loss = config.CAPITAL * config.MAX_DAILY_LOSS_PCT / 100
        if self.daily_pnl <= -max_loss or self.orb_high is None:
            return
        if not self._pre_filters(candle, df, vix):
            return

        signal = self._get_signal(candle, vwap, ema20)
        if signal == ORBSignal.NONE:
            return

        self._enter_trade(signal, candle, vwap, ema20, vix)

    def _pre_filters(self, candle, df, vix) -> bool:
        if self.prev_close:
            g = gap_pct(self.prev_close, df.iloc[0]["open"])
            if g > config.ORB_GAP_THRESHOLD and datetime.now(self.ist).time() < dtime(10, 0):
                return False
        if 0 < vix < 10.0:
            return False
        if detect_choppy(df, window=5):
            return False
        if vwap_is_flat(calculate_vwap(df)):
            return False
        return True

    def _get_signal(self, candle, vwap: float, ema20: float) -> ORBSignal:
        close = candle["close"]
        if (
            close > vwap and
            close > ema20 and
            candle["high"] > self.orb_high and
            close > self.orb_high and
            is_bullish(candle) and
            candle_body_pct(candle) > config.ORB_BODY_PCT and
            not has_resistance_nearby(self.orb_high, [], config.ORB_RESISTANCE_BUFFER)
        ):
            return ORBSignal.LONG
        if (
            close < vwap and
            close < ema20 and
            candle["low"] < self.orb_low and
            close < self.orb_low and
            is_bearish(candle) and
            candle_body_pct(candle) > config.ORB_BODY_PCT
        ):
            return ORBSignal.SHORT
        return ORBSignal.NONE

    def _map_underlying_sl(self, entry_spot: float, entry_premium: float, direction: str) -> float:
        premium_loss = entry_premium * (self.PREMIUM_LOSS_MAP_PCT / 100.0)
        underlying_move = premium_loss / max(self.DELTA_ASSUMPTION, 0.05)
        if direction == "LONG":
            return entry_spot - underlying_move
        return entry_spot + underlying_move

    def _enter_trade(self, signal: ORBSignal, candle, vwap, ema20, vix):
        spot = candle["close"]
        strike = self.api.get_atm_strike(self.index, spot)
        opt_type = "CE" if signal == ORBSignal.LONG else "PE"
        expiry = self.api.get_nearest_expiry(self.index)
        opt_symbol = self.api.build_option_symbol(self.index, expiry, strike, opt_type)
        exchange = config.EXCHANGE_MAP.get(self.index, "NFO")
        lot_size = config.LOT_SIZES.get(self.index, 50)
        qty = config.DEFAULT_LOTS * lot_size

        try:
            opt_ltp = self.api.get_ltp(exchange, opt_symbol)
            self.api.place_order(
                exchange=exchange,
                symbol=opt_symbol,
                transaction_type="BUY",
                quantity=qty,
                order_type="MARKET",
                product="MIS",
            )
        except Exception as e:
            log.error("[%s] Entry failed: %s", self.index, e)
            return

        direction_str = "LONG" if signal == ORBSignal.LONG else "SHORT"
        underlying_sl = self._map_underlying_sl(spot, opt_ltp, direction_str)
        self.position = ORBPosition(
            index=self.index,
            direction=direction_str,
            option_symbol=opt_symbol,
            option_type=opt_type,
            strike=strike,
            expiry=expiry,
            entry_premium=opt_ltp,
            current_premium=opt_ltp,
            entry_spot=spot,
            underlying_sl=underlying_sl,
            trailing_sl=underlying_sl,
            lots=config.DEFAULT_LOTS,
            entry_time=datetime.now(self.ist),
            vwap_at_entry=vwap,
            ema20_at_entry=ema20,
            vix_at_entry=vix,
            orb_high=self.orb_high,
            orb_low=self.orb_low,
        )
        self.trades_today += 1
        log.info("[%s] ENTER %s %s premium=%.2f SL=%.2f", self.index, direction_str, opt_symbol, opt_ltp, underlying_sl)

    def _manage_position(self, candle, df):
        pos = self.position
        spot = candle["close"]
        exchange = config.EXCHANGE_MAP.get(self.index, "NFO")
        lot_size = config.LOT_SIZES.get(self.index, 50)

        try:
            pos.current_premium = self.api.get_ltp(exchange, pos.option_symbol)
        except Exception:
            pass
        current_premium = pos.current_premium

        if current_premium >= pos.entry_premium * (1 + self.TRAIL_ARM_PREMIUM_PCT / 100.0):
            pos.trail_armed = True

        idx = df.index.get_loc(candle.name) if candle.name in df.index else len(df) - 1
        last_n = df.iloc[max(0, idx - config.ORB_TRAIL_CANDLES): idx + 1]

        if pos.trail_armed:
            if pos.direction == "LONG":
                new_trail = last_n["low"].min()
                if new_trail > pos.trailing_sl:
                    pos.trailing_sl = new_trail
            else:
                new_trail = last_n["high"].max()
                if new_trail < pos.trailing_sl or pos.trailing_sl == pos.underlying_sl:
                    pos.trailing_sl = new_trail

        if not pos.t1_hit and current_premium >= pos.entry_premium * (1 + self.T1_PROFIT_PCT / 100.0):
            self._exit_partial(0.5, ORBExitReason.TARGET_1)
            if self.position is None:
                return
            pos = self.position

        if not pos.t2_hit and current_premium >= pos.entry_premium * (1 + self.T2_PROFIT_PCT / 100.0):
            pos.t2_hit = True
            self._exit_position(ORBExitReason.TARGET_2)
            return

        if pos.direction == "LONG" and spot < pos.underlying_sl:
            self._exit_position(ORBExitReason.SL)
            return
        if pos.direction == "SHORT" and spot > pos.underlying_sl:
            self._exit_position(ORBExitReason.SL)
            return

        prem_sl = pos.entry_premium * (1 - config.ORB_PREMIUM_SL_PCT / 100.0)
        if current_premium <= prem_sl:
            self._exit_position(ORBExitReason.PREMIUM_SL)
            return

        if pos.trail_armed:
            if pos.direction == "LONG" and spot < pos.trailing_sl and pos.trailing_sl > pos.underlying_sl:
                self._exit_position(ORBExitReason.TRAIL_SL)
                return
            if pos.direction == "SHORT" and spot > pos.trailing_sl and pos.trailing_sl < pos.underlying_sl:
                self._exit_position(ORBExitReason.TRAIL_SL)
                return

    def _exit_partial(self, fraction: float, reason: ORBExitReason):
        pos = self.position
        if not pos:
            return
        lot_size = config.LOT_SIZES.get(self.index, 50)
        lots_to_exit = int(pos.lots * fraction)
        if lots_to_exit <= 0:
            return

        exchange = config.EXCHANGE_MAP.get(self.index, "NFO")
        qty = lots_to_exit * lot_size
        try:
            self.api.place_order(
                exchange=exchange,
                symbol=pos.option_symbol,
                transaction_type="SELL",
                quantity=qty,
                order_type="MARKET",
                product="MIS",
            )
            exit_premium = self.api.get_ltp(exchange, pos.option_symbol)
        except Exception as e:
            log.error("[%s] Partial exit failed: %s", self.index, e)
            return

        pnl = (exit_premium - pos.entry_premium) * lot_size * lots_to_exit
        pos.realized_pnl += pnl
        pos.closed_lots += lots_to_exit
        pos.t1_hit = True
        log.info("[%s] T1 partial exit %s lots=%d pnl=%.0f", self.index, pos.option_symbol, lots_to_exit, pnl)

        if pos.remaining_lots <= 0:
            self.daily_pnl += pos.realized_pnl
            self.position = None

    def _exit_position(self, reason: ORBExitReason):
        pos = self.position
        if not pos:
            return
        exchange = config.EXCHANGE_MAP.get(self.index, "NFO")
        lot_size = config.LOT_SIZES.get(self.index, 50)
        remaining_lots = max(int(pos.remaining_lots), 0)
        qty = remaining_lots * lot_size

        exit_premium = pos.current_premium
        if qty > 0:
            try:
                self.api.place_order(
                    exchange=exchange,
                    symbol=pos.option_symbol,
                    transaction_type="SELL",
                    quantity=qty,
                    order_type="MARKET",
                    product="MIS",
                )
                exit_premium = self.api.get_ltp(exchange, pos.option_symbol)
            except Exception as e:
                log.error("[%s] Exit order failed: %s", self.index, e)

        pnl_remaining = (exit_premium - pos.entry_premium) * lot_size * remaining_lots
        total_pnl = pos.realized_pnl + pnl_remaining
        self.daily_pnl += total_pnl

        self.journal.log_trade({
            "index": self.index,
            "strategy": "ORB",
            "direction": pos.direction,
            "strike": pos.strike,
            "option_type": pos.option_type,
            "expiry": pos.expiry,
            "entry_price": pos.entry_premium,
            "exit_price": exit_premium,
            "exit_reason": reason.value,
            "lots": pos.lots,
            "vix": pos.vix_at_entry,
            "orb_high": pos.orb_high,
            "orb_low": pos.orb_low,
            "spot_at_entry": pos.entry_spot,
            "vwap_at_entry": pos.vwap_at_entry,
            "ema20_at_entry": pos.ema20_at_entry,
            "underlying_sl": pos.underlying_sl,
            "notes": f"trail={pos.trailing_sl:.2f} t1_hit={pos.t1_hit} t2_hit={pos.t2_hit}",
        })
        self.position = None
        log.info("[%s] EXIT %s pnl=%.0f reason=%s", self.index, pos.option_symbol, total_pnl, reason.value)

    def set_prev_close(self, prev_close: float):
        self.prev_close = prev_close

    def reset_day(self):
        self.position = None
        self.trades_today = 0
        self.daily_pnl = 0.0
        self.orb_high = None
        self.orb_low = None

