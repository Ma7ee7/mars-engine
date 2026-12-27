@echo off
cd /d "%~dp0.."
if not exist .venv\Scripts\python.exe (echo Run scripts\Setup.cmd first. & pause & exit /b 1)
start "Mars dashboard" /min .venv\Scripts\python.exe dashboard\server.py
start "" http://127.0.0.1:8777
title Mars Engine bot
.venv\Scripts\python.exe bot\supervisor.py
pause
