"""
test_mstock.py
--------------
Step 2: Verify MStock API, token, and data feeds before live trading.

Usage:
  python test_mstock.py
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

from datetime import datetime
import pytz

import config
from config import BrokerConfig, LogConfig
from logger_setup import get_logger
from mstock_api import MStockAPI

log = get_logger("system_test")
IST = pytz.timezone(config.IST_TIMEZONE)

PASS_LABEL = "[PASS]"
FAIL_LABEL = "[FAIL]"
WARN_LABEL = "[WARN]"


def run_test(name: str, fn) -> bool:
    """Run a single test. Returns True on pass."""
    try:
        result = fn()
        if result:
            log.info(f"  {PASS_LABEL}  {name}")
        else:
            log.warning(f"  {FAIL_LABEL}  {name}")
        return bool(result)
    except Exception as e:
        log.error(f"  {FAIL_LABEL}  {name}  -->  {e}")
        return False


def main():
    log.info("=" * 55)
    log.info("  MStock System Test")
    log.info(f"  {datetime.now(IST).strftime('%d-%b-%Y  %H:%M:%S IST')}")
    log.info("=" * 55)
    log.info("")

    # Pre-flight: credentials check
    missing = BrokerConfig.validate()
    if missing:
        log.error("Missing credentials in .env: " + ", ".join(missing))
        log.error("Fill in .env and re-run get_mstock_token.bat first.")
        sys.exit(1)

    api    = MStockAPI()
    passed = 0
    total  = 0

    # Test 1: Token validity
    total += 1
    ok = run_test("Token is valid", api.is_token_valid)
    if not ok:
        log.warning("  Token invalid/expired. Run 1-get_mstock_token.bat and retry.")
    if ok:
        passed += 1

    # Test 2: Nifty LTP
    total += 1
    def test_nifty():
        ltp = api.get_ltp("NSE", "NIFTY 50")
        log.info(f"         NIFTY 50 LTP = {ltp:,.2f}")
        return ltp > 0
    if run_test("Fetch NIFTY LTP", test_nifty):
        passed += 1

    # Test 3: BankNifty LTP
    total += 1
    def test_banknifty():
        ltp = api.get_ltp("NSE", "NIFTY BANK")
        log.info(f"         BANKNIFTY LTP = {ltp:,.2f}")
        return ltp > 0
    if run_test("Fetch BANKNIFTY LTP", test_banknifty):
        passed += 1

    # Test 4: Sensex LTP
    total += 1
    def test_sensex():
        ltp = api.get_ltp("BSE", "SENSEX")
        log.info(f"         SENSEX LTP = {ltp:,.2f}")
        return ltp > 0
    if run_test("Fetch SENSEX LTP", test_sensex):
        passed += 1

    # Test 5: FinNifty LTP
    total += 1
    def test_finnifty():
        ltp = api.get_ltp("NSE", "NIFTY FIN SERVICE")
        log.info(f"         FINNIFTY LTP = {ltp:,.2f}")
        return ltp > 0
    if run_test("Fetch FINNIFTY LTP", test_finnifty):
        passed += 1

    # Test 6: India VIX
    total += 1
    def test_vix():
        vix = api.get_vix()
        log.info(f"         India VIX = {vix:.2f}")
        return vix > 0
    if run_test("Fetch India VIX", test_vix):
        passed += 1

    # Test 7: Account funds
    total += 1
    def test_funds():
        funds     = api.get_funds()
        available = funds.get("availablecash") or funds.get("net") or 0
        log.info(f"         Available funds = Rs. {float(available):,.2f}")
        return True
    if run_test("Fetch account funds", test_funds):
        passed += 1

    # Test 8: ATM option symbol builder
    total += 1
    def test_option_symbol():
        ltp    = api.get_ltp("NSE", "NIFTY 50")
        strike = api.get_atm_strike("NIFTY", ltp)
        expiry = api.get_nearest_expiry("NIFTY")
        sym    = api.build_option_symbol("NIFTY", expiry, strike, "CE")
        log.info(f"         ATM CE symbol = {sym}  (spot ~ {ltp:,.0f})")
        return len(sym) > 5
    if run_test("ATM option symbol build", test_option_symbol):
        passed += 1

    # Test 9: Config values
    total += 1
    def test_config():
        assert config.DEFAULT_LOTS >= 1,       "DEFAULT_LOTS must be >= 1"
        assert 0 < config.MAX_DAILY_LOSS_PCT <= 100
        assert config.MAX_TRADES_PER_DAY >= 1
        assert len(config.INDICES) > 0,        "No indices configured"
        log.info(
            f"         Indices={config.INDICES}  Lots={config.DEFAULT_LOTS}  "
            f"MaxLoss={config.MAX_DAILY_LOSS_PCT}%  MaxTrades={config.MAX_TRADES_PER_DAY}"
        )
        return True
    if run_test("Config values valid", test_config):
        passed += 1

    # Test 10: Journal directory writable
    total += 1
    def test_journal_dir():
        test_file = config.JOURNAL_DIR / ".write_test"
        test_file.write_text("ok")
        test_file.unlink()
        log.info(f"         Journal dir = {config.JOURNAL_DIR}")
        return True
    if run_test("Journal directory writable", test_journal_dir):
        passed += 1

    # Summary
    log.info("")
    log.info("=" * 55)
    log.info(f"  Results: {passed}/{total} tests passed")
    if passed == total:
        log.info("  All systems GO - run start_trading_bot.bat")
    else:
        log.warning(f"  {total - passed} test(s) failed - fix before trading")
    log.info("=" * 55)

    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
