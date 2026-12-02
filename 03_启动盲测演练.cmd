@echo off
chcp 65001 >nul
cd /d "%~dp001_Source"
where py >nul 2>nul
if errorlevel 1 (
  python start_replay.py
) else (
  py -3 start_replay.py
)
if errorlevel 1 pause
