@echo off
:: ============================================================
:: get_mstock_token.bat
:: Step 1 — Refresh MStock access token
:: Run this every morning before starting the trading bot.
:: ============================================================

title MStock Token Refresh
color 0A

echo.
echo  ====================================================
echo    MStock Trading Bot — Step 1: Token Refresh
echo  ====================================================
echo.

:: ── Set working directory to the script's location ──────────
cd /d "%~dp0"

:: ── Check Python is available ────────────────────────────────
python --version >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo  [ERROR] Python not found in PATH.
    echo          Install Python 3.10+ from https://python.org
    pause
    exit /b 1
)

:: ── Check .env exists ────────────────────────────────────────
if not exist ".env" (
    echo  [WARNING] .env not found. Copying from .env.template ...
    if exist ".env.template" (
        copy ".env.template" ".env" >nul
        echo  [ACTION ] Open .env and fill in your MStock credentials.
        echo            Then re-run this batch file.
        notepad ".env"
        pause
        exit /b 0
    ) else (
        echo  [ERROR] .env.template also missing. Re-download the bot files.
        pause
        exit /b 1
    )
)

:: ── Install/upgrade dependencies (first run only) ────────────
echo  [INFO  ] Checking Python packages ...
pip install -q -r requirements.txt
if %ERRORLEVEL% neq 0 (
    echo  [ERROR] pip install failed. Check requirements.txt and internet access.
    pause
    exit /b 1
)

:: ── Run token refresh ─────────────────────────────────────────
echo  [INFO  ] Requesting new access token from MStock ...
echo.
python get_mstock_token.py
if %ERRORLEVEL% neq 0 (
    echo.
    echo  [ERROR] Token refresh failed.
    echo          Check your credentials in .env and try again.
    pause
    exit /b 1
)

echo.
echo  ====================================================
echo    Token saved to .env  ✔
echo    Next step: Run test_mstock.bat
echo  ====================================================
echo.
pause
