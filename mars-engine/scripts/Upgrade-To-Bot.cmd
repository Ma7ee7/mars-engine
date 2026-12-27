@echo off
cd /d "%~dp0.."
if not exist .venv\Scripts\python.exe (echo Run scripts\Setup.cmd first. & pause & exit /b 1)
.venv\Scripts\python.exe bot\upgrade_account.py
pause
