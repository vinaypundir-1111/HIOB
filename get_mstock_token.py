"""
get_mstock_token.py
-------------------
Step 1: Generate a fresh MStock access token and write it to .env
Run this every morning before starting the trading bot.

Usage:
  python get_mstock_token.py
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

from logger_setup import get_logger
import config

log = get_logger("token_refresh")


def main():
    log.info("=" * 55)
    log.info("  MStock Token Refresh")
    log.info("=" * 55)

    # Validate credentials in .env
    missing = config.BrokerConfig.validate()
    if missing:
        log.error("Missing credentials in .env: " + ", ".join(missing))
        log.error("Open .env and fill in: " + ", ".join(missing))
        sys.exit(1)

    log.info(f"  Client Code : {config.MSTOCK_CLIENT_CODE}")
    log.info(f"  TOTP mode : {'Auto (TOTP secret set)' if config.MSTOCK_TOTP_SECRET.strip() else 'Manual OTP entry'}")
    log.info("")

    from mstock_api import MStockAPI
    api = MStockAPI()

    try:
        result = api.login()
        log.info("")
        log.info("Token refreshed successfully!")
        log.info(f"  Token  : {result['token'][:20]}...")
        log.info(f"  Expiry : {result.get('expiry', 'N/A')}")
        log.info("")
        log.info("Token saved to .env")
        log.info("Next step: run test_mstock.bat")

    except Exception as e:
        log.error("")
        log.error(f"Login failed: {e}")
        log.error("")
        log.error("Possible causes:")
        log.error("  - Wrong password in .env")
        log.error("  - OTP expired or incorrect")
        log.error("  - MStock servers unreachable (check internet)")
        sys.exit(1)


if __name__ == "__main__":
    main()
