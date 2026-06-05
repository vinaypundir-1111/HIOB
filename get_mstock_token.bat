@echo off
:: ============================================================
:: get_mstock_token.bat  --  Step 1: Refresh MStock token
:: Run every morning before starting the trading bot.
:: ============================================================

title MStock - Token Refresh
color 0A
chcp 65001 >nul 2>&1

echo.
echo  ====================================================
echo   MStock Trading Bot - Step 1: Token Refresh
echo  ====================================================
echo.

cd /d "%~dp0"

:: -- Check Python --
python --version >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo  [ERROR] Python not found in PATH.
    echo          Install Python 3.10+ from https://python.org
    echo          Make sure to tick "Add Python to PATH" during install.
    pause
    exit /b 1
)

for /f "tokens=2" %%v in ('python --version 2^>^&1') do set PYVER=%%v
echo  [INFO ] Python %PYVER% found.

:: -- Check .env --
if not exist ".env" (
    echo.
    echo  [WARN ] .env file not found.
    if exist ".env.template" (
        echo  [INFO ] Copying .env.template to .env ...
        copy ".env.template" ".env" >nul
        echo  [ACTION] Fill in your credentials in .env then re-run this file.
        echo.
        notepad ".env"
        pause
        exit /b 0
    ) else (
        echo  [ERROR] .env.template also missing.
        echo          Re-download the bot package and try again.
        pause
        exit /b 1
    )
)
echo  [INFO ] .env file found.

:: -- Install dependencies --
echo.
echo  [INFO ] Installing/verifying Python packages ...
echo          (This may take a minute on first run)
echo.

pip install --quiet --upgrade pip >nul 2>&1
pip install --quiet requests python-dotenv pandas numpy openpyxl pyotp pytz schedule colorlog
if %ERRORLEVEL% neq 0 (
    echo.
    echo  [ERROR] Package installation failed.
    echo          Check your internet connection and try again.
    pause
    exit /b 1
)
echo  [INFO ] All packages installed.

:: -- Run token refresh --
echo.
echo  [INFO ] Requesting new access token from MStock...
echo          (If TOTP secret is not set you will be asked to enter OTP manually)
echo.

python get_mstock_token.py
set TOKEN_RESULT=%ERRORLEVEL%

echo.
if %TOKEN_RESULT% equ 0 (
    echo  ====================================================
    echo   Token saved to .env successfully.
    echo   Next step: run test_mstock.bat
    echo  ====================================================
) else (
    echo  ====================================================
    echo   Token refresh FAILED.
    echo   Common fixes:
    echo     1. Check MSTOCK_CLIENT_ID and MSTOCK_PASSWORD in .env
    echo     2. Make sure you entered the OTP correctly
    echo     3. Check your internet connection
    echo  ====================================================
)
echo.
pause
exit /b %TOKEN_RESULT%
