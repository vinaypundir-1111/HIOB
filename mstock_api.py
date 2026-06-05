"""
mstock_api.py - MStock (Mirae Asset) REST API wrapper

MStock login is a TWO-STEP process:
  Step 1: POST clientCode + password  --> /openapi/typea/connect/login
  Step 2: POST clientCode + password + OTP --> /openapi/typea/session/token
"""

import os
import time
import httpx
from datetime import datetime, date, timedelta
from pathlib import Path
from dotenv import set_key, load_dotenv

from logger_setup import get_logger
import config

log      = get_logger("mstock_api")
ENV_FILE = Path(__file__).parent / ".env"


class MStockAPI:
    BASE_URL          = "https://api.mstock.trade"
    LOGIN_ENDPOINT    = f"{BASE_URL}/openapi/typea/connect/login"
    TOKEN_ENDPOINT    = f"{BASE_URL}/openapi/typea/session/token"

    def __init__(self):
        load_dotenv(ENV_FILE, override=True)
        self.client       = httpx.Client(timeout=30.0)
        self.access_token = os.getenv("MSTOCK_ACCESS_TOKEN", "")
        self._set_headers()

    # ------------------------------------------------------------------ #
    # AUTH
    # ------------------------------------------------------------------ #
    def _set_headers(self):
        self.client.headers.update({
            "Content-Type":  "application/x-www-form-urlencoded",
            "Accept":        "application/json",
            "X-Mirae-Version": "1",
        })

    def _clean_access_token(self, token: str) -> str:
        token = (token or "").strip().strip('"').strip("'")
        if token.lower().startswith("token "):
            token = token[6:].strip()
        prefix = f"{config.MSTOCK_API_KEY}:"
        if token.startswith(prefix):
            token = token[len(prefix):]
        return token

    def _auth_headers(self, include_api_key: bool = True) -> dict:
        token = self._clean_access_token(self.access_token)
        auth_token = f"{config.MSTOCK_API_KEY}:{token}" if include_api_key else token
        return {
            "X-Mirae-Version": "1",
            "Authorization": f"token {auth_token}",
            "Accept": "application/json",
        }

    def _trigger_otp(self):
        """
        Step 1: Trigger OTP by calling the login endpoint.
        """
        payload = {
            "username":   config.MSTOCK_CLIENT_CODE,
            "password":   config.MSTOCK_PASSWORD,
        }

        try:
            resp = self.client.post(self.LOGIN_ENDPOINT, data=payload)
            if resp.status_code == 200:
                log.info("OTP trigger request sent via /connect/login endpoint.")
                log.info("Check your registered mobile number for the OTP SMS.")
            else:
                log.warning(f"OTP trigger failed (HTTP {resp.status_code}): {resp.text}")
        except Exception as e:
            log.warning(f"OTP trigger failed: {e}")

    def _collect_otp(self) -> str:
        """Auto-generate from TOTP secret, or prompt user to type it."""
        secret = config.MSTOCK_TOTP_SECRET.strip()
        if secret:
            try:
                import pyotp
                otp = pyotp.TOTP(secret).now()
                log.info("TOTP generated automatically from MSTOCK_TOTP_SECRET.")
                return otp
            except Exception as e:
                log.warning(f"TOTP generation failed ({e}). Switching to manual entry.")

        print("")
        print("  --------------------------------------------------------")
        print("  Enter the OTP from your registered mobile number.")
        print("  --------------------------------------------------------")
        otp = input("  OTP: ").strip()
        return otp

    def login(self) -> dict:
        """
        Two-step MStock login. Saves the JWT token to .env.
        Returns: {"token": "...", "expiry": "..."}
        """
        using_totp = bool(config.MSTOCK_TOTP_SECRET.strip())

        # Step 1: trigger OTP
        self._trigger_otp()
        if not using_totp:
            time.sleep(3)   # give the SMS a moment to arrive

        # Step 2: collect OTP from user / TOTP
        otp = self._collect_otp()
        if not otp:
            raise RuntimeError("No OTP provided. Login aborted.")

        # Step 3: exchange OTP for token (scanner-compatible flow)
        payload = {
            "api_key":       config.MSTOCK_API_KEY,
            "request_token": otp,
            "checksum":      "L",
        }

        log.info("Submitting OTP token exchange request to MStock...")
        try:
            resp = self.client.post(self.TOKEN_ENDPOINT, data=payload)
        except httpx.ConnectError:
            raise RuntimeError(
                "Cannot reach MStock servers. Check your internet connection."
            )
        except httpx.TimeoutException:
            raise RuntimeError("MStock login request timed out.")

        if resp.status_code != 200:
            raise RuntimeError(
                f"Login failed (HTTP {resp.status_code}): {resp.text[:300]}"
            )

        try:
            data = resp.json()
        except Exception:
            raise RuntimeError(f"Unexpected response: {resp.text[:300]}")

        status = str(data.get("status", "")).upper()
        if status not in ("SUCCESS", "OK", "TRUE", "1"):
            msg = data.get("message") or data.get("msg") or str(data)
            raise RuntimeError(f"MStock rejected login: {msg}")

        token = (
            data.get("data", {}).get("access_token")
            or data.get("data", {}).get("jwtToken")
            or data.get("data", {}).get("token")
            or data.get("access_token")
            or data.get("jwtToken")
            or data.get("token")
            or ""
        )
        if not token:
            raise RuntimeError(f"Token not found in response: {data}")

        expiry = (
            data.get("data", {}).get("tokenExpiry")
            or data.get("data", {}).get("expiry")
            or ""
        )

        set_key(str(ENV_FILE), "MSTOCK_ACCESS_TOKEN", token)
        set_key(str(ENV_FILE), "MSTOCK_TOKEN_EXPIRY", str(expiry))
        self.access_token = token
        self._set_headers()

        log.info("Login successful. Token saved to .env")
        return {"token": token, "expiry": expiry}

    def is_token_valid(self) -> bool:
        if not self.access_token:
            return False
        try:
            # Use a quote endpoint that is already proven to work in this setup.
            ltp = self.get_ltp("NSE", "NIFTY 50")
            return ltp > 0
        except Exception:
            return False

    def ensure_logged_in(self):
        if not self.is_token_valid():
            log.warning("Token invalid or missing. Re-logging in...")
            self.login()

    # ------------------------------------------------------------------ #
    # MARKET DATA
    # ------------------------------------------------------------------ #
    def get_ltp(self, exchange: str, symbol: str) -> float:
        quote_key = f"{exchange}:{symbol}"
        resp = self.client.get(
            f"{self.BASE_URL}/openapi/typea/instruments/quote/ltp",
            headers=self._auth_headers(),
            params=[("i", quote_key)],
        )
        resp.raise_for_status()
        payload = resp.json()
        data = payload.get("data", {}).get(quote_key, {})
        return float(data.get("last_price", 0.0))

    def get_quote(self, exchange: str, symbol: str) -> dict:
        quote_key = f"{exchange}:{symbol}"
        resp = self.client.get(
            f"{self.BASE_URL}/openapi/typea/instruments/quote/ohlc",
            headers=self._auth_headers(),
            params=[("i", quote_key)],
        )
        resp.raise_for_status()
        payload = resp.json()
        q = payload.get("data", {}).get(quote_key, {})
        ohlc = q.get("ohlc", {})
        return {
            **q,
            "open": ohlc.get("open"),
            "high": ohlc.get("high"),
            "low": ohlc.get("low"),
            "close": ohlc.get("close"),
            "previousClose": ohlc.get("close"),
        }

    def get_candles(self, exchange: str, symbol: str,
                    interval: str, from_dt: datetime, to_dt: datetime) -> list:
        exch_map = {"NSE": "1", "NFO": "2", "CDS": "3", "BSE": "4", "BFO": "5"}
        exch_code = exch_map.get(exchange, exchange)
        url = f"{self.BASE_URL}/openapi/typea/instruments/historical/{exch_code}/{symbol}/{interval}"
        params = {
            "from": from_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "to": to_dt.strftime("%Y-%m-%d %H:%M:%S"),
        }
        resp = self.client.get(url, headers=self._auth_headers(), params=params)
        resp.raise_for_status()
        return resp.json().get("data", {}).get("candles", [])

    def get_vix(self) -> float:
        try:
            return self.get_ltp("NSE", "INDIA VIX")
        except Exception as e:
            log.warning(f"Could not fetch VIX: {e}")
            return 0.0

    def get_atm_strike(self, index: str, spot: float) -> int:
        interval = config.STRIKE_INTERVALS.get(index, 50)
        return round(spot / interval) * interval

    def get_nearest_expiry(self, index: str) -> str:
        today          = date.today()
        target_weekday = 3 if index != "SENSEX" else 4
        days_ahead     = (target_weekday - today.weekday()) % 7
        if days_ahead == 0:
            days_ahead = 7
        expiry = today + timedelta(days=days_ahead)
        return expiry.strftime("%d%b%y").upper()

    def build_option_symbol(self, index: str, expiry: str,
                             strike: int, opt_type: str) -> str:
        return f"{index}{expiry}{strike}{opt_type}"

    def get_option_chain(self, index: str, expiry: str) -> list:
        params = {"index": index, "expiry": expiry}
        resp   = self.client.get(
            f"{self.BASE_URL}/openapi/typea/optionchain", headers=self._auth_headers(), params=params
        )
        resp.raise_for_status()
        return resp.json().get("data", [])

    # ------------------------------------------------------------------ #
    # ORDERS / POSITIONS
    # ------------------------------------------------------------------ #
    def place_order(self, exchange: str, symbol: str,
                    transaction_type: str, quantity: int,
                    order_type: str = "MARKET", price: float = 0.0,
                    product: str = "MIS") -> dict:
        payload = {
            "exchange":         exchange,
            "tradingsymbol":    symbol,
            "transaction_type": transaction_type,
            "quantity":         quantity,
            "order_type":       order_type,
            "price":            price,
            "product":          product,
            "validity":         "DAY",
        }
        log.info(
            f"Placing {transaction_type} order: {symbol} "
            f"qty={quantity} type={order_type}"
        )
        resp = self.client.post(
            f"{self.BASE_URL}/openapi/typea/orders/reg",
            headers=self._auth_headers(),
            data=payload,
        )
        resp.raise_for_status()
        data = resp.json()
        if str(data.get("status", "")).upper() not in ("SUCCESS", "OK", "TRUE"):
            raise RuntimeError(f"Order failed: {data.get('message', data)}")
        log.info(f"Order placed. ID: {data.get('data', {}).get('order_id', 'N/A')}")
        return data.get("data", {})

    def get_positions(self) -> list:
        resp = self.client.get(
            f"{self.BASE_URL}/openapi/typea/portfolio/positions",
            headers=self._auth_headers(),
        )
        resp.raise_for_status()
        return resp.json().get("data", {}).get("positions", []) or resp.json().get("data", [])

    def get_orders(self) -> list:
        resp = self.client.get(
            f"{self.BASE_URL}/openapi/typea/orders",
            headers=self._auth_headers(),
        )
        resp.raise_for_status()
        return resp.json().get("data", [])

    def get_funds(self) -> dict:
        endpoints = (
            "/openapi/typea/funds/margin",
            "/openapi/typea/funds",
        )
        last_error = None
        for ep in endpoints:
            try:
                resp = self.client.get(
                    f"{self.BASE_URL}{ep}",
                    headers=self._auth_headers(),
                )
                if resp.status_code == 404:
                    continue
                resp.raise_for_status()
                return resp.json().get("data", {}) or {}
            except Exception as exc:
                last_error = exc
                continue

        if last_error:
            log.warning("Could not fetch funds from known endpoints: %s", last_error)
        return {}

    def square_off_all(self):
        positions = self.get_positions()
        for pos in positions:
            net_qty = int(pos.get("netQty", 0))
            if net_qty == 0:
                continue
            txn = "SELL" if net_qty > 0 else "BUY"
            try:
                self.place_order(
                    exchange=pos["exchange"],
                    symbol=pos["tradingsymbol"],
                    transaction_type=txn,
                    quantity=abs(net_qty),
                    order_type="MARKET",
                    product="MIS",
                )
            except Exception as e:
                log.error(f"Square-off failed for {pos.get('tradingsymbol')}: {e}")
        log.info("Square-off complete.")
