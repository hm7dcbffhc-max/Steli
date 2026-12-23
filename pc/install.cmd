@echo off
cd /d "%~dp0"
title Steli
set "MODS=pywebview"
set "OLD="
ver | find " 6.1." >nul && goto oldwin
ver | find " 6.2." >nul && goto oldwin
ver | find " 6.3." >nul && set "OLD=1"
if defined OLD set "MODS=pywebview==4.4.1 pythonnet==3.0.5"
set "PY="
if exist "python\python.exe" goto inner
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto nopy
if defined OLD goto pip
%PY% -c "import webview" >nul 2>nul
if not errorlevel 1 goto ready
:pip
echo Installing %MODS%, please wait...
%PY% -m pip install --disable-pip-version-check %MODS%
if errorlevel 1 goto fail
:ready
%PY% steli.pyw --install
if errorlevel 3 exit /b 3
call run.cmd
exit /b 0
:inner
set "PY=python\python.exe"
goto ready
:nopy
if defined OLD goto nopyold
echo Python is not installed. Install it from python.org and run this file again.
start "" https://www.python.org/downloads/
pause
exit /b 1
:nopyold
echo Python is not installed. Windows 8.1 needs Python 3.11.9.
echo Tick "Add python.exe to PATH" in the installer, then run this file again.
if defined PROCESSOR_ARCHITEW6432 goto py64
if /i "%PROCESSOR_ARCHITECTURE%"=="AMD64" goto py64
start "" https://www.python.org/ftp/python/3.11.9/python-3.11.9.exe
pause
exit /b 1
:py64
start "" https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe
pause
exit /b 1
:oldwin
echo This Windows is too old. Steli needs Windows 8.1, 10 or 11.
pause
exit /b 2
:fail
echo Installation failed. Check the internet connection and send a photo of this window.
pause
exit /b 1
