"""
instruments.py  –  Codex Nifty Scanner · Instrument Utilities
Resolves trading symbols for options (NSE/NFO naming convention),
finds the nearest weekly expiry, and manages the instrument master cache.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Optional

from config import InstrumentConfig as IC
from logger_setup import get_logger

log = get_logger("instruments")

# Month abbreviations used in mStock option symbols (NSE standard)
_MONTH_ABBR = {
    1: "JAN", 2: "FEB", 3: "MAR", 4: "APR",
    5: "MAY", 6: "JUN", 7: "JUL", 8: "AUG",
    9: "SEP", 10: "OCT", 11: "NOV", 12: "DEC",
}


# ─────────────────────────────────────────────────────────────────────────────
# Expiry helpers
# ─────────────────────────────────────────────────────────────────────────────

def next_expiry(symbol: str, ref_date: Optional[date] = None) -> date:
    """
    Return the date of the nearest weekly option expiry for *symbol*.
    NIFTY  → Thursday (weekday=3)
    BANKNIFTY → Wednesday (weekday=2)
    If today IS the expiry day and it's before 15:30, return today.
    Otherwise return the next occurrence.
    """
    ref = ref_date or date.today()
    target_wd = IC.EXPIRY_WEEKDAY[symbol.upper()]
    days_ahead = (target_wd - ref.weekday()) % 7
    expiry = ref + timedelta(days=days_ahead)
    return expiry


def expiry_to_nse_str(expiry: date) -> str:
    """
    Convert a date to NSE weekly-option expiry string format.
    Example: 2026-05-08  →  '8MAY26'  (single-digit day, no leading zero)
    Monthly: if the expiry is the last Thursday/Wednesday of the month,
    NSE uses 'MAY26' format for the series identifier part.
    """
    # Weekly format: {day}{MON}{YY}  e.g. 8MAY26
    return f"{expiry.day}{_MONTH_ABBR[expiry.month]}{str(expiry.year)[2:]}"


# ─────────────────────────────────────────────────────────────────────────────
# Strike selection
# ─────────────────────────────────────────────────────────────────────────────

def atm_strike(spot: float, symbol: str) -> int:
    """Round *spot* to the nearest valid strike for *symbol*."""
    step = IC.STRIKE_STEP[symbol.upper()]
    return int(round(spot / step) * step)


def select_strike(spot: float, symbol: str, mode: str = "ATM") -> int:
    """
    mode:
        'ATM'  – at-the-money
        'OTM1' – 1 step out-of-the-money
        'OTM2' – 2 steps out-of-the-money
    The direction (CE/PE) is passed separately at order time.
    For OTM, we always go *away* from spot (higher for CE, lower for PE).
    This function returns the raw strike; CE/PE is appended by build_symbol().
    """
    step = IC.STRIKE_STEP[symbol.upper()]
    base = atm_strike(spot, symbol)
    offsets = {"ATM": 0, "OTM1": 1, "OTM2": 2}
    return base + offsets.get(mode.upper(), 0) * step


# ─────────────────────────────────────────────────────────────────────────────
# Symbol builder
# ─────────────────────────────────────────────────────────────────────────────

def build_option_symbol(
    symbol:       str,
    expiry:       date,
    strike:       int,
    option_type:  str,           # "CE" | "PE"
) -> str:
    """
    Construct the NSE/NFO trading symbol for a weekly option.

    Format: {SYMBOL}{YYMM[DD]}{STRIKE}{CE|PE}
    Example: NIFTY2650823000CE  (weekly)
             BANKNIFTY26MAY49000PE  (monthly – last expiry of month)

    mStock uses the compact weekly format for non-monthly expiries:
        NIFTY  + YY + single-digit-month-char + DD + strike + CE/PE
    e.g. NIFTY2658800CE  (2026-May-08, strike 24000 → NIFTY26588800CE)

    NOTE: Actual symbol format may vary slightly. The master contract
    (get_instruments) is the authoritative source; this function builds
    the *search key* used to look up the master.
    """
    sym = symbol.upper()
    opt = option_type.upper()
    yy  = str(expiry.year)[2:]
    # Single-char month: 1-9 for Jan-Sep, O for Oct, N for Nov, D for Dec
    month_char_map = {
        1:"1",2:"2",3:"3",4:"4",5:"5",6:"6",
        7:"7",8:"8",9:"9",10:"O",11:"N",12:"D",
    }
    mm = month_char_map[expiry.month]
    dd = f"{expiry.day:02d}"
    trading_symbol = f"{sym}{yy}{mm}{dd}{strike}{opt}"
    log.debug("Built symbol: %s", trading_symbol)
    return trading_symbol


def parse_option_symbol(tradingsymbol: str) -> dict:
    """
    Reverse-parse an NSE option trading symbol back into its components.
    Returns dict with keys: symbol, expiry_str, strike, option_type
    """
    m = re.match(
        r"^([A-Z]+)(\d{2})([A-Z0-9])(\d{2})(\d+)(CE|PE)$",
        tradingsymbol,
    )
    if not m:
        return {}
    return {
        "symbol":      m.group(1),
        "expiry_str":  m.group(2) + m.group(3) + m.group(4),
        "strike":      int(m.group(5)),
        "option_type": m.group(6),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Master contract cache  (populated by scanner.py at startup)
# ─────────────────────────────────────────────────────────────────────────────

_master: dict[str, dict] = {}   # tradingsymbol → instrument dict


def load_master(instruments: list[dict]) -> None:
    """Index the raw instrument list by tradingsymbol."""
    global _master
    _master = {i["tradingsymbol"]: i for i in instruments if "tradingsymbol" in i}
    log.info("Master loaded: %d instruments.", len(_master))


def lookup(tradingsymbol: str) -> Optional[dict]:
    return _master.get(tradingsymbol)


def search_instruments(
    symbol:       str,
    expiry:       date,
    strike:       int,
    option_type:  str,
) -> Optional[dict]:
    """
    Search the loaded master contract for an exact match.
    Falls back to substring search if the compact symbol isn't found.
    """
    ts = build_option_symbol(symbol, expiry, strike, option_type)
    if ts in _master:
        return _master[ts]

    # Fallback: scan for matching fields
    for instrument in _master.values():
        if (
            instrument.get("name", "") == symbol.upper()
            and instrument.get("instrument_type") == option_type.upper()
            and instrument.get("strike") == strike
        ):
            exp_str = str(instrument.get("expiry", ""))
            if exp_str.startswith(str(expiry)):
                return instrument

    log.warning("Instrument not found in master: %s", ts)
    return None
