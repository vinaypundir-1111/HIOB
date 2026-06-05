@echo off
:: ============================================================
:: start_trading_bot.bat  --  Step 3: Live trading
::
:: - Verifies token (auto-refreshes if stale)
:: - Runs ORB strategy for selected indices
:: - Writes every trade to today's Excel journal
:: - Hard exit at 15:15 IST
:: - Press Ctrl+C to stop gracefully (squares off positions)
:: ============================================================

title MStock - Live Trading Bot
color 0E
chcp 65001 >nul 2>&1

echo.
echo  ====================================================
echo   MStock Trading Bot - Step 3: LIVE TRADING
echo   WARNING: Real money is at risk
echo  ====================================================
echo.

cd /d "%~dp0"

:: -- Prerequisites --
python --version >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo  [ERROR] Python not found.
    pause
    exit /b 1
)

if not exist ".env" (
    echo  [ERROR] .env missing. Run get_mstock_token.bat first.
    pause
    exit /b 1
)

:: -- Create required folders --
if not exist "logs"             mkdir logs
if not exist "journals"         mkdir journals
if not exist "backtest_results" mkdir backtest_results
if not exist "strategies"       mkdir strategies
if not exist "strategies\__init__.py" (
    echo. > "strategies\__init__.py"
)

echo.
echo  Select Index to Trade:
echo   1. NIFTY
echo   2. BANKNIFTY
echo   3. SENSEX
echo   4. FINNIFTY
echo   5. ALL
echo.
echo  (You can type numbers like 1,3 or names like NIFTY,SENSEX)
set /p IDX_INPUT="  Index [5]: "
if "%IDX_INPUT%"=="" set IDX_INPUT=5

:: -- Safety confirmation --
set /p CONFIRM="  Type YES to start live trading: "
if /i not "%CONFIRM%"=="YES" (
    echo  Aborted. No trades placed.
    pause
    exit /b 0
)

echo.
echo  [INFO ] Date    : %DATE%
echo  [INFO ] Time    : %TIME%
echo  [INFO ] Logs    : logs\
echo  [INFO ] Journal : journals\
echo.

:: -- Verify token is still valid --
echo  [INFO ] Verifying token...
python -c "from mstock_api import MStockAPI; api=MStockAPI(); api.ensure_logged_in(); print('[INFO ] Token OK')"
if %ERRORLEVEL% neq 0 (
    echo  [WARN ] Token check failed. Attempting refresh...
    python get_mstock_token.py
    if %ERRORLEVEL% neq 0 (
        echo  [ERROR] Token refresh failed. Cannot start trading.
        pause
        exit /b 1
    )
)

echo.
echo  ====================================================
echo   Bot is running. Press Ctrl+C to stop gracefully.
echo   All trades will be logged to the daily journal.
echo  ====================================================
echo.

python trading_bot.py --index "%IDX_INPUT%"

echo.
echo  ====================================================
echo   Bot stopped.
echo   Check today's journal in the journals\ folder.
echo  ====================================================
echo.
pause
