@echo off
setlocal

if exist "%~dp0project\src\perflens" (
    set "ROOT=%~dp0project"
    set "RESULTS=%~dp0results"
) else (
    for %%I in ("%~dp0..\..") do set "ROOT=%%~fI"
    set "RESULTS=%~dp0results"
)

set "PYTHON=%LOCALAPPDATA%\Python\bin\python.exe"
if not exist "%PYTHON%" (
    echo PerfLens E2E requires the registered Python 3.12+ executable at:
    echo %PYTHON%
    exit /b 10
)

if not exist "%RESULTS%" mkdir "%RESULTS%"

set "PYTHONUTF8=1"
if /i "%~1"=="NAME_START_ONLY" goto :name_start_only
"%PYTHON%" "%ROOT%\tools\windows_e2e\run_presentmon_probe.py" --root "%ROOT%" --output "%RESULTS%"
set "PROBE_EXIT=%ERRORLEVEL%"
"%PYTHON%" "%ROOT%\tools\windows_e2e\probe_process_name_start_order.py" --root "%ROOT%" --output "%RESULTS%"
set "NAME_START_EXIT=%ERRORLEVEL%"
"%PYTHON%" "%ROOT%\tools\windows_e2e\run_capture.py" --root "%ROOT%" --output "%RESULTS%"
set "CAPTURE_EXIT=%ERRORLEVEL%"
"%PYTHON%" "%ROOT%\tools\windows_e2e\run_wpr_recovery.py" --root "%ROOT%" --output "%RESULTS%"
set "RECOVERY_EXIT=%ERRORLEVEL%"

if not "%PROBE_EXIT%"=="0" exit /b %PROBE_EXIT%
if not "%NAME_START_EXIT%"=="0" exit /b %NAME_START_EXIT%
if not "%CAPTURE_EXIT%"=="0" exit /b %CAPTURE_EXIT%
exit /b %RECOVERY_EXIT%

:name_start_only
"%PYTHON%" "%ROOT%\tools\windows_e2e\probe_process_name_start_order.py" --root "%ROOT%" --output "%RESULTS%"
exit /b %ERRORLEVEL%
