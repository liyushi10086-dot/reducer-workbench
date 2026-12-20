@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File ".\start_workbench.ps1"
if errorlevel 1 pause
