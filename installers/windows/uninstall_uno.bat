@echo off
title Uno Uninstaller (Windows)
set "DESKTOP=%USERPROFILE%\Desktop\Uno.lnk"
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Uno.lnk"
if exist "%DESKTOP%" del "%DESKTOP%" && echo [OK] Removed Desktop shortcut
if exist "%STARTUP%" del "%STARTUP%" && echo [OK] Removed Startup shortcut
echo Shortcuts removed. Your backend\.env and uno.db memory database were kept safe.
pause
