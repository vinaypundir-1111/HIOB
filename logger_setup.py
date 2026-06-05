"""
logger_setup.py - Coloured console + rotating file logger
"""

import logging
import os
from logging.handlers import RotatingFileHandler
from datetime import date
from pathlib import Path

# Import LogConfig safely so this file works even if config is partly loaded
try:
    from config import LogConfig, LOG_DIR, LOG_LEVEL
    _log_dir   = LogConfig.log_dir
    _log_level = LogConfig.level
except ImportError:
    _log_dir   = Path(__file__).parent / "logs"
    _log_level = "INFO"
    _log_dir.mkdir(parents=True, exist_ok=True)

# Try coloured output; fall back to plain if colorlog not installed
try:
    import colorlog as _colorlog
    _HAS_COLOR = True
except ImportError:
    _HAS_COLOR = False


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    level = getattr(logging, str(_log_level).upper(), logging.INFO)
    logger.setLevel(level)

    # -- Console handler --------------------------------------------------
    ch = logging.StreamHandler()
    if _HAS_COLOR:
        import colorlog
        fmt = colorlog.ColoredFormatter(
            "%(log_color)s%(asctime)s [%(levelname)-8s] %(name)s%(reset)s  %(message)s",
            datefmt="%H:%M:%S",
            log_colors={
                "DEBUG":    "cyan",
                "INFO":     "green",
                "WARNING":  "yellow",
                "ERROR":    "red",
                "CRITICAL": "bold_red",
            },
        )
    else:
        fmt = logging.Formatter(
            "%(asctime)s [%(levelname)-8s] %(name)s  %(message)s",
            datefmt="%H:%M:%S",
        )
    ch.setFormatter(fmt)
    logger.addHandler(ch)

    # -- File handler (rotating) ------------------------------------------
    log_file = Path(_log_dir) / f"trading_{date.today():%Y%m%d}.log"
    fh = RotatingFileHandler(
        log_file, maxBytes=10 * 1024 * 1024, backupCount=7, encoding="utf-8"
    )
    fh.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)-8s] %(name)s  %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    ))
    logger.addHandler(fh)

    return logger
