@echo off
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw -3 steli.pyw & exit /b 0)
where pythonw >nul 2>nul && (start "" pythonw steli.pyw & exit /b 0)
start "" steli.pyw
