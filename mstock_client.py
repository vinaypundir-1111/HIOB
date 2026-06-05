from __future__ import annotations
import os
import json
import logging
import getpass
import io
import csv
from datetime import date
from pathlib import Path
from typing import Optional, Dict, List, Any

import httpx
from config import BrokerConfig

logger = logging.getLogger("mstock_client")

class AuthError(Exception):
    """Raised on authentication failures."""
    pass

class APIError(Exception):
    """Raised on API request failures."""
    pass

class MStockClient:
    """
    mStock API Client for authentication, order placement, and data retrieval.
    Adapted from working logic in the scanner folder.
    """
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or BrokerConfig.API_KEY
        self.base_url = BrokerConfig.BASE_URL.rstrip("/")
        self.token_file = Path(BrokerConfig.TOKEN_FILE)
        self.access_token = os.getenv("MSTOCK_ACCESS_TOKEN")
        self._client = httpx.Client(timeout=httpx.Timeout(10.0, read=30.0))

    def authenticate(self, force: bool = False) -> str:
        """
        Authenticate with mStock. If force=True, initiates OTP login.
        Otherwise, attempts to load from cached token file or .env.
        """
        if not force:
            # Try to load cached token
            if self.token_file.exists():
                try:
                    data = json.loads(self.token_file.read_text())
                    if data.get("date") == str(date.today()):
                        self.access_token = data.get("access_token")
                        if self.access_token:
                            return self.access_token
                except Exception:
                    pass
            
            if self.access_token:
                return self.access_token

        # Perform fresh login
        return self._do_login()

    def _do_login(self) -> str:
        username = BrokerConfig.CLIENT_CODE
        password = BrokerConfig.PASSWORD

        if not username:
            username = input("m.Stock username/client code: ").strip()
        if not password:
            password = getpass.getpass("m.Stock password: ").strip()

        print("Requesting OTP from m.Stock...")
        login_res = self._post_form("/openapi/typea/connect/login", {
            "username": username,
            "password": password
        })
        
        if login_res.get("status") != "success":
            raise AuthError(f"Login failed: {login_res}")

        otp = input("Enter OTP received from m.Stock: ").strip()
        if not otp:
            raise AuthError("OTP cannot be empty.")

        print("Generating access token...")
        token_res = self._post_form("/openapi/typea/session/token", {
            "api_key": self.api_key,
            "request_token": otp,
            "checksum": "L",
        })
        
        data = token_res.get("data") or {}
        access_token = data.get("access_token")
        
        if token_res.get("status") != "success" or not access_token:
            raise AuthError(f"Token generation failed: {token_res}")

        self.access_token = access_token
        
        # Save to token file
        self.token_file.write_text(json.dumps({
            "date": str(date.today()),
            "access_token": access_token
        }))
        
        return access_token

    def _post_form(self, path: str, data: dict) -> dict:
        headers = {
            "X-Mirae-Version": "1",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        res = self._client.post(f"{self.base_url}{path}", headers=headers, data=data)
        return self._json_or_raise(res)

    def _headers(self) -> dict:
        if not self.access_token:
            self.authenticate()
        return {
            "X-Mirae-Version": "1",
            "Authorization": f"token {self.api_key}:{self.access_token}",
            "Accept": "application/json",
        }

    def _json_or_raise(self, res: httpx.Response) -> dict:
        try:
            payload = res.json()
        except ValueError:
            payload = {"raw": res.text}
        
        if res.status_code >= 400 or payload.get("status") == "error":
            raise APIError(f"m.Stock HTTP {res.status_code}: {payload}")
        return payload

    def get_funds(self) -> dict:
        res = self._client.get(f"{self.base_url}/openapi/typea/funds/margin", headers=self._headers())
        data = self._json_or_raise(res)
        return data.get("data") or {}

    def get_ltp(self, exchange: str, tradingsymbol: str) -> float:
        # mStock LTP expects a list of symbols
        symbol = f"{exchange}:{tradingsymbol}"
        res = self._client.get(f"{self.base_url}/openapi/typea/instruments/quote/ltp", 
                              headers=self._headers(), params={"i": symbol})
        payload = self._json_or_raise(res)
        data = payload.get("data", {}).get(symbol, {})
        return float(data.get("last_price", 0.0))

    def get_historical_data(self, exchange: str, symbol: str, interval: str, start: str, end: str) -> List[Any]:
        # mStock uses numeric codes for exchanges in historical data
        exch_map = {"NSE": "1", "NFO": "2", "BSE": "4"}
        exch_code = exch_map.get(exchange, exchange)
        
        url = f"{self.base_url}/openapi/typea/instruments/historical/{exch_code}/{symbol}/{interval}"
        res = self._client.get(url, headers=self._headers(), params={"from": start, "to": end})
        payload = self._json_or_raise(res)
        
        data = payload.get("data", {})
        if isinstance(data, dict):
            return data.get("candles") or []
        return []

    def get_instruments(self, exchange: str) -> List[dict]:
        url = f"{self.base_url}/openapi/typea/instruments/scriptmaster"
        res = self._client.get(url, headers=self._headers())
        if res.status_code != 200:
            raise APIError(f"Failed to fetch instruments: {res.status_code}")
        
        reader = csv.DictReader(io.StringIO(res.text))
        return [row for row in reader if row.get("exchange") == exchange]

    def place_order(self, **kwargs) -> str:
        # Simplified order placement logic
        url = f"{self.base_url}/openapi/typea/orders/place"
        res = self._client.post(url, headers=self._headers(), data=kwargs)
        payload = self._json_or_raise(res)
        return payload.get("data", {}).get("order_id", "")
