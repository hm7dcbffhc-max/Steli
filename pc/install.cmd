@echo off
cd /d "%~dp0"
title Steli
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto nopy
%PY% -c "import webview" >nul 2>nul
if not errorlevel 1 goto ready
echo Installing pywebview, please wait...
%PY% -m pip install --disable-pip-version-check pywebview
if errorlevel 1 pause
:ready
%PY% steli.pyw --install
call run.cmd
exit /b 0
:nopy
echo Python is not installed. Install it from python.org and run this file again.
start "" https://www.python.org/downloads/
pause
exit /b 1
