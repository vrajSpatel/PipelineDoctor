@echo off
cd /d "%~dp0"
start "Generator" .venv\Scripts\python -m demo.generator
start "Server" .venv\Scripts\python -m pipeline_doctor serve
timeout /t 5 >nul
start http://localhost:8000
