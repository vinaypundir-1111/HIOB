"""
excel_journal.py - Daily trading journal in Excel
Creates journals/trading_journal_YYYYMMDD.xlsx on first trade of the day.
"""

from pathlib import Path
from datetime import date, datetime
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

import config
from logger_setup import get_logger

log = get_logger("journal")

COLUMNS = [
    "Date", "Time", "Index", "Strategy", "Direction",
    "Strike", "Option Type", "Expiry",
    "Entry Price", "Exit Price", "Exit Reason",
    "Points Captured", "Lots", "P&L (Rs.)",
    "VIX at Entry", "ORB High", "ORB Low",
    "Spot at Entry", "VWAP at Entry", "EMA20 at Entry",
    "Underlying SL", "Notes",
]

HEADER_FILL  = PatternFill("solid", fgColor="1F3864")
PROFIT_FILL  = PatternFill("solid", fgColor="E2EFDA")
LOSS_FILL    = PatternFill("solid", fgColor="FCE4D6")
ALT_FILL     = PatternFill("solid", fgColor="DAEEF3")
THIN         = Side(style="thin", color="AAAAAA")
BORDER       = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


class TradingJournal:
    def __init__(self, trade_date=None):
        self.trade_date = trade_date or date.today()
        self.filepath   = (
            config.JOURNAL_DIR
            / f"trading_journal_{self.trade_date:%Y%m%d}.xlsx"
        )
        self._wb = None
        self._ws = None

    def _load_or_create(self):
        if self.filepath.exists():
            self._wb = openpyxl.load_workbook(self.filepath)
            self._ws = self._wb["Trades"]
        else:
            self._create_new()

    def _create_new(self):
        self._wb = openpyxl.Workbook()
        self._ws = self._wb.active
        self._ws.title = "Trades"
        self._write_header()
        self._build_summary_sheet(self._wb.create_sheet("Summary"))
        self._build_config_sheet(self._wb.create_sheet("Config"))
        self._wb.save(self.filepath)
        log.info(f"New journal created: {self.filepath}")

    def _hdr_cell(self, cell, value):
        cell.value     = value
        cell.font      = Font(bold=True, color="FFFFFF", size=10, name="Calibri")
        cell.fill      = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border    = BORDER

    def _write_header(self):
        self._ws.freeze_panes = "A2"
        self._ws.row_dimensions[1].height = 28
        for ci, col in enumerate(COLUMNS, 1):
            self._hdr_cell(self._ws.cell(1, ci), col)
        widths = [12,10,12,14,11,9,11,10,14,14,16,14,7,14,
                  12,11,10,14,14,14,14,30]
        for ci, w in enumerate(widths, 1):
            self._ws.column_dimensions[get_column_letter(ci)].width = w

    def _build_summary_sheet(self, ws):
        for ci, h in enumerate(["Metric", "Value"], 1):
            self._hdr_cell(ws.cell(1, ci), h)
        rows = [
            ("Date",           self.trade_date.strftime("%d-%b-%Y")),
            ("Total Trades",   "=COUNTA(Trades!A2:A10000)-1"),
            ("Total P&L",      "=SUM(Trades!N2:N10000)"),
            ("Winning Trades", "=COUNTIF(Trades!N2:N10000,\">0\")"),
            ("Losing Trades",  "=COUNTIF(Trades!N2:N10000,\"<0\")"),
            ("Win Rate %",     "=IF(B3=0,0,B4/B3*100)"),
            ("Avg Win",        "=AVERAGEIF(Trades!N2:N10000,\">0\")"),
            ("Avg Loss",       "=AVERAGEIF(Trades!N2:N10000,\"<0\")"),
            ("Max Win",        "=MAX(Trades!N2:N10000)"),
            ("Max Loss",       "=MIN(Trades!N2:N10000)"),
            ("Avg VIX",        "=AVERAGE(Trades!O2:O10000)"),
        ]
        for ri, (k, v) in enumerate(rows, 2):
            c1 = ws.cell(ri, 1, k)
            c2 = ws.cell(ri, 2, v)
            for c in (c1, c2):
                c.border = BORDER
                c.font   = Font(size=9)
                if ri % 2 == 0:
                    c.fill = ALT_FILL
        ws.column_dimensions["A"].width = 20
        ws.column_dimensions["B"].width = 22

    def _build_config_sheet(self, ws):
        rows = [
            ("Parameter",        "Value"),
            ("Capital (Rs.)",    config.CAPITAL),
            ("Default Lots",     config.DEFAULT_LOTS),
            ("Max Daily Loss %", config.MAX_DAILY_LOSS_PCT),
            ("Max Trades/Day",   config.MAX_TRADES_PER_DAY),
            ("ORB Candle TF",    f"{config.ORB_CANDLE_TF} min"),
            ("No Trade Before",  config.ORB_NO_TRADE_BEFORE),
            ("Hard Exit Time",   config.ORB_HARD_EXIT_TIME),
            ("Gap Threshold %",  config.ORB_GAP_THRESHOLD),
            ("Min Body %",       config.ORB_BODY_PCT),
            ("Premium SL %",     config.ORB_PREMIUM_SL_PCT),
            ("Trail Candles",    config.ORB_TRAIL_CANDLES),
            ("Indices",          ", ".join(config.INDICES)),
        ]
        for ri, (k, v) in enumerate(rows, 1):
            c1 = ws.cell(ri, 1, k)
            c2 = ws.cell(ri, 2, v)
            if ri == 1:
                self._hdr_cell(c1, k)
                self._hdr_cell(c2, v)
            else:
                c1.border = BORDER
                c2.border = BORDER
                c1.font   = Font(size=9)
                c2.font   = Font(size=9, bold=True)
        ws.column_dimensions["A"].width = 22
        ws.column_dimensions["B"].width = 25

    def log_trade(self, trade: dict):
        self._load_or_create()
        ws       = self._ws
        ts       = datetime.now()
        lot_size = config.LOT_SIZES.get(trade.get("index", "NIFTY"), 50)
        lots     = trade.get("lots", config.DEFAULT_LOTS)
        entry    = trade.get("entry_price", 0)
        exit_    = trade.get("exit_price", 0)
        mult     = 1 if trade.get("direction", "LONG") == "LONG" else -1
        points   = mult * (exit_ - entry)
        pnl      = points * lot_size * lots

        row_vals = [
            ts.strftime("%d-%b-%Y"),
            ts.strftime("%H:%M:%S"),
            trade.get("index", ""),
            trade.get("strategy", "ORB"),
            trade.get("direction", ""),
            trade.get("strike", ""),
            trade.get("option_type", ""),
            trade.get("expiry", ""),
            entry, exit_,
            trade.get("exit_reason", ""),
            round(points, 2),
            lots,
            round(pnl, 2),
            trade.get("vix", ""),
            trade.get("orb_high", ""),
            trade.get("orb_low", ""),
            trade.get("spot_at_entry", ""),
            trade.get("vwap_at_entry", ""),
            trade.get("ema20_at_entry", ""),
            trade.get("underlying_sl", ""),
            trade.get("notes", ""),
        ]

        nr = ws.max_row + 1
        alt = nr % 2 == 0
        for ci, val in enumerate(row_vals, 1):
            c = ws.cell(nr, ci, val)
            c.border    = BORDER
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.font      = Font(size=9, name="Calibri")
            if ci == 14:
                c.fill = PROFIT_FILL if pnl >= 0 else LOSS_FILL
                c.font = Font(size=9, bold=True,
                              color="375623" if pnl >= 0 else "9C0006")
            elif alt:
                c.fill = ALT_FILL

        for ci in [9, 10, 12, 14, 19, 20, 21]:
            ws.cell(nr, ci).number_format = "#,##0.00"

        self._wb.save(self.filepath)
        log.info(
            f"Trade logged --> {trade.get('index')} | {trade.get('direction')} | "
            f"P&L Rs. {pnl:,.0f} | {trade.get('exit_reason')}"
        )

    def get_daily_pnl(self) -> float:
        self._load_or_create()
        total = 0.0
        for row in self._ws.iter_rows(min_row=2, values_only=True):
            if row[13] is not None:
                try:
                    total += float(row[13])
                except (TypeError, ValueError):
                    pass
        return total

    def get_trade_count(self) -> int:
        self._load_or_create()
        return sum(1 for row in self._ws.iter_rows(min_row=2, values_only=True)
                   if row[0] is not None)
