@echo off
:: ============================================================
:: backtest_strategy.bat  --  Step 4: Backtest
::
:: Output: backtest_results\backtest_YYYYMMDD_HHMMSS.xlsx
:: ============================================================

title MStock - Backtest
color 0D
chcp 65001 >nul 2>&1

echo.
echo  ====================================================
echo   MStock Trading Bot - Step 4: Backtest
echo  ====================================================
echo.

cd /d "%~dp0"

python --version >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo  [ERROR] Python not found.
    pause
    exit /b 1
)

if not exist "backtest_results" mkdir backtest_results

echo  Enter the backtest parameters below.
echo  Press Enter to accept the default shown in [brackets].
echo.

set /p FROM_DATE="  From date  (DD-MM-YYYY)                          : "
set /p TO_DATE="  To date    (DD-MM-YYYY)                          : "

echo.
echo  Select Index:
echo   1. NIFTY
echo   2. BANKNIFTY
echo   3. SENSEX
echo   4. FINNIFTY
echo   5. ALL
echo.
echo  (You can type numbers like 1,3 or names like NIFTY,SENSEX)
set /p IDX_INPUT="  Index [5]: "
if "%IDX_INPUT%"=="" set IDX_INPUT=5

set /p LOTS="  Lots       [1]                                    : "
if "%LOTS%"=="" set LOTS=1

:: Validate dates
if "%FROM_DATE%"=="" (
    echo  [ERROR] From date cannot be empty.
    pause
    exit /b 1
)
if "%TO_DATE%"=="" (
    echo  [ERROR] To date cannot be empty.
    pause
    exit /b 1
)

:: Pass raw input to Python for more robust parsing
set CMD=python backtest_strategy.py --from "%FROM_DATE%" --to "%TO_DATE%" --lots %LOTS% --index "%IDX_INPUT%"

echo.
echo  [INFO ] Running: %CMD%
echo.

%CMD%

if %ERRORLEVEL% neq 0 (
    echo.
    echo  [ERROR] Backtest failed. Check the error above.
    pause
    exit /b 1
)

echo.
echo  ====================================================
echo   Backtest complete!
echo   Report saved in: backtest_results\
echo  ====================================================
echo.

pause
