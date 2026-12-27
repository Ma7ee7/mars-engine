@echo off
cd /d "%~dp0.."
if not exist logs\state mkdir logs\state
type nul > logs\state\stop.flag
echo Mars will stop after the current game.
timeout /t 5 >nul
