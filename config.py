"""
config.py - Central configuration for Trading Bot
Loads .env and exposes typed settings + config classes.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).parent
# Force local .env to win over any stale OS/user env vars.
# utf-8-sig handles BOM-prefixed .env files safely.
load_dotenv(BASE_DIR / ".env", override=True, encoding="utf-8-sig")

# ── MStock Credentials ───────────────────────────────────────────────────────
MSTOCK_CLIENT_CODE  = os.getenv("MSTOCK_CLIENT_CODE", "")
MSTOCK_API_KEY      = os.getenv("MSTOCK_API_KEY", "")
MSTOCK_PASSWORD     = os.getenv("MSTOCK_PASSWORD", "")
MSTOCK_TOTP_SECRET  = os.getenv("MSTOCK_TOTP_SECRET", os.getenv("MSTOCK_TOTP", ""))   # leave blank for manual OTP
MSTOCK_ACCESS_TOKEN = os.getenv("MSTOCK_ACCESS_TOKEN", "")
MSTOCK_API_BASE     = os.getenv("MSTOCK_API_BASE", os.getenv("MSTOCK_BASE_URL", "https://api.mstock.trade"))

# ── Instrument Universe ──────────────────────────────────────────────────────
INDICES = [i.strip() for i in os.getenv("INDICES", "NIFTY,BANKNIFTY,SENSEX,FINNIFTY").split(",")]

LOT_SIZES = {
    "NIFTY":     50,
    "BANKNIFTY": 15,
    "SENSEX":    10,
    "FINNIFTY":  40,
}

EXCHANGE_MAP = {
    "NIFTY":     "NFO",
    "BANKNIFTY": "NFO",
    "SENSEX":    "BFO",
    "FINNIFTY":  "NFO",
}

UNDERLYING_EXCHANGE = {
    "NIFTY":     "NSE",
    "BANKNIFTY": "NSE",
    "SENSEX":    "BSE",
    "FINNIFTY":  "NSE",
}

STRIKE_INTERVALS = {
    "NIFTY":     50,
    "BANKNIFTY": 100,
    "SENSEX":    100,
    "FINNIFTY":  50,
}

# ── Trading Rules ────────────────────────────────────────────────────────────
DEFAULT_LOTS       = int(os.getenv("DEFAULT_LOTS", 1))
CAPITAL            = float(os.getenv("CAPITAL", 100000))
MAX_DAILY_LOSS_PCT = float(os.getenv("MAX_DAILY_LOSS_PCT", 2.0))
MAX_TRADES_PER_DAY = int(os.getenv("MAX_TRADES_PER_DAY", 2))

# ── ORB Strategy ─────────────────────────────────────────────────────────────
ORB_CANDLE_TF         = int(os.getenv("ORB_CANDLE_TF", 3))
ORB_NO_TRADE_BEFORE   = os.getenv("ORB_NO_TRADE_BEFORE", "09:30")
ORB_HARD_EXIT_TIME    = os.getenv("ORB_HARD_EXIT_TIME", "15:15")
ORB_GAP_THRESHOLD     = float(os.getenv("ORB_GAP_THRESHOLD", 1.2))
ORB_BODY_PCT          = float(os.getenv("ORB_BODY_PCT", 60.0))
ORB_RESISTANCE_BUFFER = float(os.getenv("ORB_RESISTANCE_BUFFER", 0.3))
ORB_PREMIUM_SL_PCT    = float(os.getenv("ORB_PREMIUM_SL_PCT", 25.0))
ORB_TRAIL_CANDLES     = int(os.getenv("ORB_TRAIL_CANDLES", 3))
VIX_SYMBOL            = "INDIA VIX"

# ── Paths ─────────────────────────────────────────────────────────────────────
LOG_LEVEL    = os.getenv("LOG_LEVEL", "INFO")
LOG_DIR      = BASE_DIR / os.getenv("LOG_DIR", "logs")
JOURNAL_DIR  = BASE_DIR / os.getenv("JOURNAL_DIR", "journals")
BACKTEST_DIR = BASE_DIR / os.getenv("BACKTEST_DIR", "backtest_results")

for _d in [LOG_DIR, JOURNAL_DIR, BACKTEST_DIR]:
    _d.mkdir(parents=True, exist_ok=True)

# ── Market Timings (IST) ──────────────────────────────────────────────────────
MARKET_OPEN  = "09:15"
MARKET_CLOSE = "15:30"
IST_TIMEZONE = "Asia/Kolkata"


# ─────────────────────────────────────────────────────────────────────────────
# Config classes (for code that does: from config import BrokerConfig / LogConfig)
# ─────────────────────────────────────────────────────────────────────────────

class BrokerConfig:
    """Broker / credential settings."""
    client_code      = MSTOCK_CLIENT_CODE
    api_key          = MSTOCK_API_KEY
    password         = MSTOCK_PASSWORD
    totp_secret      = MSTOCK_TOTP_SECRET
    access_token     = MSTOCK_ACCESS_TOKEN
    api_base         = MSTOCK_API_BASE
    indices          = INDICES
    lot_sizes        = LOT_SIZES
    exchange_map     = EXCHANGE_MAP
    underlying_exch  = UNDERLYING_EXCHANGE
    strike_intervals = STRIKE_INTERVALS
    default_lots     = DEFAULT_LOTS
    capital          = CAPITAL
    max_daily_loss_pct = MAX_DAILY_LOSS_PCT
    max_trades_per_day = MAX_TRADES_PER_DAY

    @classmethod
    def validate(cls) -> list:
        missing = []
        if not cls.client_code:
            missing.append("MSTOCK_CLIENT_CODE")
        if not cls.api_key:
            missing.append("MSTOCK_API_KEY")
        if not cls.password:
            missing.append("MSTOCK_PASSWORD")
        return missing


class LogConfig:
    """Logging settings."""
    level    = LOG_LEVEL
    log_dir  = LOG_DIR

    @staticmethod
    def get_log_path():
        from datetime import date
        return LOG_DIR / f"trading_{date.today():%Y%m%d}.log"


class StrategyConfig:
    """ORB strategy parameters."""
    candle_tf         = ORB_CANDLE_TF
    no_trade_before   = ORB_NO_TRADE_BEFORE
    hard_exit_time    = ORB_HARD_EXIT_TIME
    gap_threshold     = ORB_GAP_THRESHOLD
    body_pct          = ORB_BODY_PCT
    resistance_buffer = ORB_RESISTANCE_BUFFER
    premium_sl_pct    = ORB_PREMIUM_SL_PCT
    trail_candles     = ORB_TRAIL_CANDLES
    market_open       = MARKET_OPEN
    market_close      = MARKET_CLOSE
    ist_timezone      = IST_TIMEZONE
    # Backward-compat defaults for EMA strategy modules.
    EMA_FAST = int(os.getenv("EMA_FAST", 9))
    EMA_SLOW = int(os.getenv("EMA_SLOW", 21))
    EMA_TREND = int(os.getenv("EMA_TREND", 50))
    RSI_PERIOD = int(os.getenv("RSI_PERIOD", 14))
    RSI_BULL_MIN = float(os.getenv("RSI_BULL_MIN", 55))
    RSI_BULL_MAX = float(os.getenv("RSI_BULL_MAX", 75))
    RSI_BEAR_MIN = float(os.getenv("RSI_BEAR_MIN", 25))
    RSI_BEAR_MAX = float(os.getenv("RSI_BEAR_MAX", 45))
    VOLUME_MULTIPLIER = float(os.getenv("VOLUME_MULTIPLIER", 1.5))
    SL_PCT = float(os.getenv("SL_PCT", 40.0))
    TARGET1_PCT = float(os.getenv("TARGET1_PCT", 30.0))
    TARGET2_PCT = float(os.getenv("TARGET2_PCT", 60.0))
    RISK_PCT_PER_TRADE = float(os.getenv("RISK_PCT_PER_TRADE", 2.0))
    STRATEGY = os.getenv("STRATEGY", "EMA_CROSSOVER")


class InstrumentConfig:
    """Backward-compat instrumentation config for legacy scanner modules."""
    SYMBOLS = INDICES
    LOT_SIZE = LOT_SIZES
    STRIKE_STEP = STRIKE_INTERVALS
