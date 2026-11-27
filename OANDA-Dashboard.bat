@echo off
REM OANDA Bot Performance Dashboard - read-only, http://127.0.0.1:5050
call C:\Projects\b-team\ibkr_mcp_server\venv\Scripts\activate.bat
cd /d C:\Projects\AI-Trading\OANDA-Dashboard
set PYTHONIOENCODING=utf-8
python app.py
