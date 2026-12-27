@echo off
cd /d "%~dp0.."
if not exist .venv\Scripts\python.exe (echo Run scripts\Setup.cmd first. & pause & exit /b 1)
.venv\Scripts\python.exe tests\verify.py %*
pause
