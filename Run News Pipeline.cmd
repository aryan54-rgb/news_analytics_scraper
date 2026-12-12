@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Missing project Python environment. See README.md for setup.
    pause
    exit /b 1
)
echo Nashik Kumbh news pipeline
echo 1. Rebuild CSV and Excel from saved data ^(offline^)
echo 2. Collect fresh news and rebuild CSV and Excel ^(online, may take hours^)
echo 3. Exit
choice /c 123 /n /m "Choose 1, 2 or 3: "
set "selection=%errorlevel%"
if "%selection%"=="3" exit /b 0
set "mode="
if "%selection%"=="2" set "mode=--refresh"
".venv\Scripts\python.exe" -u run_pipeline.py %mode%
set "result=%errorlevel%"
pause
exit /b %result%

