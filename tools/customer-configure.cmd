@echo off
setlocal
set "DEBUG="
set "PWDEBUG="
set "PYTHONHOME="
set "PYTHONPATH="
start "" "%~dp0app\python\pythonw.exe" -I -B "%~dp0customer_delivery.py" configure
exit /b
