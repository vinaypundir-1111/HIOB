@echo off
:: ============================================================
:: test_mstock.bat  --  Step 2: System test
:: Verifies API, token, LTP feeds, funds, journal directory.
:: All tests must pass before running start_trading_bot.bat
:: ============================================================

title MStock - System Test
color 0B
chcp 65001 >nul 2>&1

echo.
echo  ====================================================
echo   MStock Trading Bot - Step 2: System Test
echo  ====================================================
echo.

cd /d "%~dp0"

:: -- Prerequisites --
python --version >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo  [ERROR] Python not found. Run get_mstock_token.bat first.
    pause
    exit /b 1
)

if not exist ".env" (
    echo  [ERROR] .env missing. Run get_mstock_token.bat first.
    pause
    exit /b 1
)

:: -- Ensure strategies folder exists --
if not exist "strategies" mkdir strategies
if not exist "strategies\__init__.py" (
    echo. > "strategies\__init__.py"
)

:: -- Run tests --
echo  [INFO ] Running system diagnostics...
echo.
python test_mstock.py
set TEST_RESULT=%ERRORLEVEL%

echo.
if %TEST_RESULT% equ 0 (
    echo  ====================================================
    echo   ALL TESTS PASSED
    echo   You can now run start_trading_bot.bat
    echo  ====================================================
) else (
    echo  ====================================================
    echo   SOME TESTS FAILED
    echo   Review the errors above and fix before trading.
    echo  ====================================================
)
echo.
pause
exit /b %TEST_RESULT%
