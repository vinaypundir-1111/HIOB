# MStock ORB Trading Bot

Automated options trading for **NIFTY, BANKNIFTY, SENSEX, FINNIFTY** using the
Opening Range Breakout (ORB) strategy on MStock (Mirae Asset) broker.

---

## 📁 Folder Structure

```
trading_bot/
├── .env.template          ← Copy to .env, fill credentials
├── config.py              ← All strategy parameters
├── requirements.txt       ← Python dependencies
│
├── get_mstock_token.py    ← Token refresh logic
├── test_mstock.py         ← System sanity checks
├── trading_bot.py         ← Live trading engine
├── backtest_strategy.py   ← Historical backtester
│
├── strategy.py            ← Strategy engine + ORBStrategy
│
├── utils/
│   ├── mstock_api.py      ← MStock REST API wrapper
│   ├── excel_journal.py   ← Daily trade journal in Excel
│   ├── indicators.py      ← VWAP, EMA, ATR, candle analysis
│   └── logger.py          ← Coloured console + file logging
│
├── logs/                  ← Daily log files (auto-created)
├── journals/              ← Daily Excel journals (auto-created)
└── backtest_results/      ← Backtest Excel reports (auto-created)
```

---

## 🚀 Quick Start

### Step 0 — First-time setup

```
1. Install Python 3.10+ (https://python.org)
2. Copy .env.template → .env
3. Fill in: MSTOCK_CLIENT_ID, MSTOCK_PASSWORD, MSTOCK_TOTP_SECRET
```

### Step 1 — Every morning (before market opens)

```
Double-click: get_mstock_token.bat
```
Fetches a fresh JWT token from MStock and writes it to `.env`.

### Step 2 — Run system test

```
Double-click: test_mstock.bat
```
Verifies: token validity · LTP feeds · funds · option symbol building.
All 10 tests must pass before going live.

### Step 3 — Start live trading

```
Double-click: start_trading_bot.bat
```
Type **YES** when prompted. Bot runs until 15:30 IST or Ctrl+C.

### Step 4 — Backtest

```
Double-click: backtest_strategy.bat
```
Enter date range, index, lots. Excel report generated in `backtest_results/`.

---

## 📊 ORB Strategy Rules

| Rule | Value |
|------|-------|
| No trade before | 09:30 IST |
| Hard exit | 15:15 IST |
| Candle timeframe | 3 minutes |
| Min candle body | 60% of range |
| Gap skip threshold | > 1.2% → wait 45 min |
| VIX | Rising or stable only |
| Max trades/day | 2 |
| Max daily loss | 2% of capital |
| Underlying SL (CALL) | Below breakout candle low |
| Underlying SL (PUT) | Above breakout candle high |
| Premium SL | 25% of entry premium |
| Trailing SL | Below/above previous 3 candles |

---

## 📒 Trading Journal (Excel)

Created automatically at: `journals/trading_journal_YYYYMMDD.xlsx`

**Sheets:**
- **Trades** — Every trade with entry/exit, P&L, strategy params
- **Summary** — Auto-formula summary (win rate, avg win/loss, etc.)
- **Config** — Snapshot of strategy config at session start

**Columns:** Index · Strategy · Direction · Strike · Expiry ·
Entry Price · Exit Price · Exit Reason · Points Captured · Lots ·
P&L · VIX · ORB High · ORB Low · VWAP · EMA20 · SL · Notes

---

## ⚙️ Customisation

Edit `config.py` or the `.env` file to change:
- `INDICES` — which markets to trade
- `DEFAULT_LOTS` — position size (default: 1)
- `CAPITAL` — for daily loss calculations
- `MAX_DAILY_LOSS_PCT` — circuit breaker
- `ORB_BODY_PCT` — candle body filter

---

## ⚠️ Disclaimer

This software is for **educational purposes**. Trading options carries
significant financial risk. Always paper-trade before going live.
Past backtest performance does not guarantee future results.
