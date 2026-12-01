@echo off
setlocal
chcp 65001 >nul
if not exist "%~dp0..\app\python\python.exe" goto wrong_folder
"%~dp0..\app\python\python.exe" -I -B "%~dp0local_update.py"
set "status=%errorlevel%"
pause
exit /b %status%
:wrong_folder
echo Поместите папку обновления рядом со штатным запускателем коллектора.
echo Журнал находится в %%LOCALAPPDATA%%\MAX-Logistics-Collector-Updater\update-log.json.
pause
exit /b 1
