@echo off
title Discord Erisim Araci
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
    echo Python bulunamadi. https://www.python.org/downloads/ adresinden kurun
    echo ve kurulumda "Add Python to PATH" kutusunu isaretleyin.
    pause
    exit /b
)
echo Discord kapatiliyor (proxy ile yeniden acilacak)...
taskkill /IM Discord.exe /F >nul 2>nul
python discord_bypass.py --discord
pause
