@echo off
setlocal EnableDelayedExpansion
title Uno Installer (Windows)

set "UNO_ROOT=%~dp0..\.."
for %%I in ("%UNO_ROOT%") do set "UNO_ROOT=%%~fI"

echo === Uno Personal AI Agent — Windows Installer ===
echo Project root: %UNO_ROOT%

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python 3.12+ not found on PATH. Install Python first: https://www.python.org/downloads/
    pause
    exit /b 1
)

if not exist "%UNO_ROOT%\backend\.env" (
    copy "%UNO_ROOT%\.env.example" "%UNO_ROOT%\backend\.env" >nul
    echo [OK] Created backend\.env from template. Add your API key there!
) else (
    echo [OK] Found existing backend\.env
)

REM Create silent launcher (starts backend server + auto-hiding hanging widget + background voice listener!)
set "LAUNCHER=%UNO_ROOT%\installers\windows\launch_uno.vbs"
(
    echo Set WshShell = CreateObject("WScript.Shell"^)
    echo WshShell.CurrentDirectory = "%UNO_ROOT%\backend"
    echo WshShell.Run "pythonw -m app.server", 0, False
    echo WScript.Sleep 1500
    echo WshShell.CurrentDirectory = "%UNO_ROOT%"
    echo WshShell.Run "pythonw ""%UNO_ROOT%\desktop\uno_widget.py""", 0, False
    echo WshShell.Run "pythonw ""%UNO_ROOT%\desktop\uno_voice.py""", 0, False
) > "%LAUNCHER%"
echo [OK] Created silent launcher: %LAUNCHER%

REM Create Desktop shortcut ("Uno")
set "DESKTOP=%USERPROFILE%\Desktop\Uno.lnk"
cscript //nologo //e:vbscript "%TEMP%\uno_mklnk.vbs" >nul 2>nul
(
    echo Set oWS = CreateObject("WScript.Shell"^)
    echo Set oLink = oWS.CreateShortcut("%DESKTOP%"^)
    echo oLink.TargetPath = "wscript.exe"
    echo oLink.Arguments = """%LAUNCHER%"""
    echo oLink.WorkingDirectory = "%UNO_ROOT%"
    echo oLink.Description = "Start Uno AI Agent + Top-Right Hanging Widget"
    echo oLink.Save
) > "%TEMP%\uno_mklnk.vbs"
cscript //nologo "%TEMP%\uno_mklnk.vbs"
del "%TEMP%\uno_mklnk.vbs" >nul 2>nul
echo [OK] Created Desktop shortcut: %DESKTOP%

echo.
choice /C YN /M "Start Uno automatically when Windows logs in"
if errorlevel 2 goto :skip_startup
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Uno.lnk"
(
    echo Set oWS = CreateObject("WScript.Shell"^)
    echo Set oLink = oWS.CreateShortcut("%STARTUP%"^)
    echo oLink.TargetPath = "wscript.exe"
    echo oLink.Arguments = """%LAUNCHER%"""
    echo oLink.WorkingDirectory = "%UNO_ROOT%"
    echo oLink.Save
) > "%TEMP%\uno_mkstart.vbs"
cscript //nologo "%TEMP%\uno_mkstart.vbs"
del "%TEMP%\uno_mkstart.vbs" >nul 2>nul
echo [OK] Added Startup shortcut: %STARTUP%

:skip_startup
echo.
echo Done! Double-click "Uno" on your Desktop to launch Uno + the hanging widget.
echo Web UI: http://127.0.0.1:8787  |  Wake phrase: "Uno lets work"
echo Sleep mode: automatic after 3 minutes of inactivity.
pause
