@echo off
setlocal
if not defined MAX_COLLECTOR_PYTHON (
    if exist "%~dp0.venv\Scripts\python.exe" (
        set "MAX_COLLECTOR_PYTHON=%~dp0.venv\Scripts\python.exe"
    ) else (
        set "MAX_COLLECTOR_PYTHON=python"
    )
)
set "PYTHONPATH=%~dp0src;%PYTHONPATH%"
"%MAX_COLLECTOR_PYTHON%" -m max_logistics_collector.offline_desktop %*
set "offline_exit=%errorlevel%"
if not "%offline_exit%"=="0" (
    echo.
    echo docs\offline-flights.md
    if not defined MAX_COLLECTOR_NO_PAUSE pause
)
exit /b %offline_exit%
