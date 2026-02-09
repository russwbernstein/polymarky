@echo off
echo ======================================================================
echo POLYMARKET TRADING SYSTEM
echo ======================================================================
echo.
echo 1. Start All Scanners (Orchestrator)
echo 2. Wave Scanner Only
echo 3. Insider Tracker Only
echo 4. Initialize Database
echo 5. Test Discord Notifications
echo 6. Exit
echo.
set /p choice="Enter choice (1-6): "

if "%choice%"=="1" (
    echo.
    echo Starting orchestrator (wave scanner + insider tracker)...
    echo Press Ctrl+C to stop.
    echo.
    python orchestrator.py
    pause
)

if "%choice%"=="2" (
    echo.
    echo Starting wave scanner...
    echo Press Ctrl+C to stop.
    echo.
    python polymarket_wave_scanner.py
    pause
)

if "%choice%"=="3" (
    echo.
    echo Starting insider tracker...
    echo Press Ctrl+C to stop.
    echo.
    python insider_wallet_tracker.py
    pause
)

if "%choice%"=="4" (
    echo.
    echo Initializing database...
    python database.py
    pause
)

if "%choice%"=="5" (
    echo.
    echo Testing Discord notifications...
    python notifications.py
    pause
)

if "%choice%"=="6" exit
