@echo off
setlocal
rem Optional explicit interpreter; otherwise use the local venv or PATH.
if not defined MAX_COLLECTOR_PYTHON (
    if exist "%~dp0.venv\Scripts\python.exe" (
        set "MAX_COLLECTOR_PYTHON=%~dp0.venv\Scripts\python.exe"
    ) else (
        set "MAX_COLLECTOR_PYTHON=python"
    )
)
"%MAX_COLLECTOR_PYTHON%" -m max_logistics_collector.desktop %*
set "desktop_exit=%errorlevel%"
if not "%desktop_exit%"=="0" (
    echo.
    echo docs\desktop-cases.md
    if not defined MAX_COLLECTOR_NO_PAUSE pause
)
exit /b %desktop_exit%
