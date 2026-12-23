@echo off
rem PC daily runs (scheduled tasks registered by setup_task.ps1):
rem   run_daily.bat close   weekdays 15:40 (stockDB_close): regular-session bars only (REG, 1-minute bars up to
rem                         the closing auction)
rem   run_daily.bat         weekdays 20:15 (stockDB_daily): final Kiwoom daily bars (KRX, AL = last trade incl.
rem                         after-hours/NXT, record only) and REG for any day the 15:40 run missed
rem Both then run local_publish.py (Korean indicators + dashboard files + chart zip -> commit/push to main -> the
rem site deploys on push; ~16:00 for the 15:40 run), then write the xval inputs (our setup verdicts and strategy-room
rem predictions into %STOCKDB_DATA%\xval; the cloud xval skill only compares them with StockEasy screens).
rem The 20:15 run then collects per-stock investor flows (~20 min) last, so they never delay publishing.
rem Kiwoom keys work only from IPs registered on the Kiwoom portal, so Korean prices are collected here.
rem Needs user environment variables: KIWOOM_APPKEY, KIWOOM_SECRETKEY, GH_TOKEN (this repository, Contents read/write)
rem This repository folder is for the scheduled tasks: local_publish.py stops if tracked files are modified.
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
if not defined STOCKDB_DATA set "STOCKDB_DATA=%USERPROFILE%\Documents\stockDB\data"
if not defined STOCKDB_PY set "STOCKDB_PY=%USERPROFILE%\Documents\stockDB\.venv\Scripts\python.exe"
set "GITHUB_REPOSITORY=leehc9415/equity_research_dashboard"
set "LOGDIR=%STOCKDB_DATA%\..\logs"
if not exist "%LOGDIR%" mkdir "%LOGDIR%"
set "LOG=%LOGDIR%\daily.log"
echo ===== %date% %time% %1 >> "%LOG%"
if not exist "%STOCKDB_PY%" (
  echo [!] Python not found: %STOCKDB_PY% >> "%LOG%"
  exit /b 1
)
if /i "%1"=="close" (
  "%STOCKDB_PY%" -m src.prices.kiwoom_kr daily --venue close >> "%LOG%" 2>&1
) else (
  "%STOCKDB_PY%" -m src.prices.kiwoom_kr daily --venue both >> "%LOG%" 2>&1
)
if errorlevel 1 (
  echo [!] collection failed >> "%LOG%"
  exit /b 1
)
"%STOCKDB_PY%" local_publish.py >> "%LOG%" 2>&1
set "PUBLISH=%errorlevel%"
echo publish exit %PUBLISH% >> "%LOG%"
set "PYTHONPATH=%CD%"
"%STOCKDB_PY%" tools\xval_setups.py compute >> "%LOG%" 2>&1
echo xval setups exit %errorlevel% >> "%LOG%"
"%STOCKDB_PY%" tools\xval_setups.py trim >> "%LOG%" 2>&1
"%STOCKDB_PY%" tools\xval_predict.py predict >> "%LOG%" 2>&1
set "XVAL=%errorlevel%"
echo xval predict exit %XVAL% >> "%LOG%"
if /i not "%1"=="close" (
  "%STOCKDB_PY%" -m src.prices.kiwoom_flows stocks >> "%LOG%" 2>&1
  if errorlevel 1 echo [!] stock flows incomplete >> "%LOG%"
)
if not "%PUBLISH%"=="0" exit /b %PUBLISH%
exit /b %XVAL%
