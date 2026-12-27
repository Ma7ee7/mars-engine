@echo off
title Play Mars
cd /d "%~dp0.."
.venv\Scripts\python.exe play\server.py %*
if errorlevel 1 pause
