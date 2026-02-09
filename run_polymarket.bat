@echo off
echo ================================================================================
echo POLYMARKET ARBITRAGE SYSTEM
echo ================================================================================
echo.
echo 1. Quick Test (verify connection)
echo 2. Full Market Scan
echo 3. Fed Rate Analyzer
echo 4. Exit
echo.
set /p choice="Enter choice (1-4): "

if "%choice%"=="1" (
    echo.
    echo Running quick test...
    python quick_test.py
    pause
)

if "%choice%"=="2" (
    echo.
    echo Running full market scanner...
    python polymarket_scanner.py
    pause
)

if "%choice%"=="3" (
    echo.
    echo Running Fed rate analyzer...
    python fed_analyzer.py
    pause
)

if "%choice%"=="4" exit

