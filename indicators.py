"""
indicators.py - Technical indicator calculations (pure pandas, no TA-lib)
"""

import pandas as pd
import numpy as np


def calculate_vwap(df: pd.DataFrame) -> pd.Series:
    typical = (df["high"] + df["low"] + df["close"]) / 3
    return (typical * df["volume"]).cumsum() / df["volume"].cumsum()


def calculate_ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def calculate_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    hl  = df["high"] - df["low"]
    hc  = (df["high"] - df["close"].shift()).abs()
    lc  = (df["low"]  - df["close"].shift()).abs()
    tr  = pd.concat([hl, hc, lc], axis=1).max(axis=1)
    return tr.rolling(period).mean()


def candle_body_pct(candle: pd.Series) -> float:
    total = candle["high"] - candle["low"]
    if total == 0:
        return 0.0
    return abs(candle["close"] - candle["open"]) / total * 100


def is_bullish(candle: pd.Series) -> bool:
    return candle["close"] > candle["open"]


def is_bearish(candle: pd.Series) -> bool:
    return candle["close"] < candle["open"]


def opening_range(df: pd.DataFrame, start_time: str, end_time: str) -> dict:
    mask   = (df.index.strftime("%H:%M") >= start_time) & \
             (df.index.strftime("%H:%M") <= end_time)
    subset = df[mask]
    if subset.empty:
        return {"high": None, "low": None}
    return {"high": subset["high"].max(), "low": subset["low"].min()}


def gap_pct(prev_close: float, current_open: float) -> float:
    if prev_close == 0:
        return 0.0
    return abs((current_open - prev_close) / prev_close) * 100


def has_resistance_nearby(price: float, levels: list, buffer_pct: float = 0.3) -> bool:
    return any(abs(lvl - price) / price * 100 <= buffer_pct for lvl in levels)


def detect_choppy(df: pd.DataFrame, window: int = 5) -> bool:
    if len(df) < window:
        return False
    recent = df.tail(window)

    # Multiple wick candles
    wick_count = sum(1 for _, r in recent.iterrows() if candle_body_pct(r) < 40)
    if wick_count >= window // 2:
        return True

    # Inside bars
    inside = 0
    for i in range(1, len(recent)):
        cur  = recent.iloc[i]
        prev = recent.iloc[i - 1]
        if cur["high"] < prev["high"] and cur["low"] > prev["low"]:
            inside += 1
    if inside >= window // 2:
        return True

    # Tiny range vs ATR
    atr = calculate_atr(df).iloc[-1]
    rng = recent["high"].max() - recent["low"].min()
    if atr > 0 and rng < atr * 0.6:
        return True

    return False


def vwap_is_flat(vwap_series: pd.Series, window: int = 5, threshold: float = 0.05) -> bool:
    if len(vwap_series) < window:
        return False
    recent = vwap_series.tail(window)
    slope  = abs(recent.iloc[-1] - recent.iloc[0]) / recent.iloc[0] * 100
    return slope < threshold
