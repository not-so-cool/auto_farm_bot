@echo off
title auto_farm_bot
cd /d "%~dp0"

:start
echo Checking phone connection...
.\adb.exe start-server >nul 2>&1
.\adb.exe get-state >nul 2>&1
if errorlevel 1 (
    echo.
    echo No phone found. Connect it by USB with USB debugging on
    echo ^(or run auto_connect.bat in the main scrcpy folder for wireless^).
    echo.
    .\adb.exe devices
    goto again
)

echo Phone connected. Starting auto_farm_bot...
python auto_farm_bot.py

:again
echo.
choice /c RQ /n /m "Press R to run again, or Q to quit: "
if errorlevel 2 exit /b
echo.
goto start
