@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto nopy
%PY% -c "import webview" >nul 2>nul
if not errorlevel 1 goto ready
echo Встановлюю потрібний модуль, зачекай...
%PY% -m pip install --disable-pip-version-check pywebview
:ready
%PY% steli.pyw --install
echo Готово. Ярлик «Стелі» на робочому столі.
call run.cmd
exit /b 0
:nopy
echo Python не знайдено. Встанови його з https://www.python.org/downloads/ і запусти цей файл ще раз.
pause
exit /b 1
