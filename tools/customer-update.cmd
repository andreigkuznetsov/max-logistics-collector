@echo off
setlocal
chcp 65001 >nul
set "installed=%~dp0..\app\python\python.exe"
set "worker=%~dp0..\.mlc-update\update-python\python.exe"
echo Журнал: %LOCALAPPDATA%\MAX-Logistics-Collector-Updater\update-log.json
if exist "%worker%" goto run_worker
if not exist "%installed%" goto wrong_folder
"%installed%" -I -B "%~dp0local_update.py" --prepare-runner
if errorlevel 1 goto failed
if exist "%worker%" goto run_worker
set "worker=%installed%"
:run_worker
"%worker%" -I -B "%~dp0local_update.py"
set "status=%errorlevel%"
pause
exit /b %status%
:wrong_folder
echo Поместите папку обновления рядом со штатным запускателем коллектора.
:failed
pause
exit /b 1
