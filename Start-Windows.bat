@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
set "PYTHONHOME="
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  where py >nul 2>nul
  if errorlevel 1 (
    python -c "import sys; assert sys.version_info[:2] == (3,12)" || goto needpython
    python -m venv .venv || goto fail
  ) else (
    py -3.12 -m venv .venv || goto needpython
  )
)
"%PY%" -c "import sys; assert sys.version_info[:2] == (3,12)" || goto needpython
set "ZHIYE_LOCAL=0"
if /I "%~1"=="--local" set "ZHIYE_LOCAL=1"
if "%ZHIYE_LOCAL%"=="1" (
  "%PY%" -m pip install -r requirements-local.txt || goto fail
  "%PY%" fetch_models.py || goto fail
) else (
  "%PY%" -c "import fastapi,uvicorn,mcp,langgraph.graph" 2>nul || "%PY%" -m pip install -r requirements.txt || goto fail
)
set "HF_HUB_OFFLINE=1"
if /I "%~1"=="--check" (
  "%PY%" -c "from tools_mcp import mcp; from app import app; assert mcp('calendar',{'day':'2026-12-30'})['day']=='2026-12-30'; print('Source launcher OK')" || goto fail
) else (
  "%PY%" desktop_server.py --browser || goto fail
)
popd
exit /b 0
:needpython
echo Install Python 3.12 x64 from python.org or download the portable Windows ZIP.
:fail
popd
if /I not "%~1"=="--check" pause
exit /b 1
