@echo off
rem The one start command. Starts llmop:
rem   admin page + local /v1   http://127.0.0.1:8781  (this computer only, always on)
rem   public API               http://127.0.0.1:8782/<secret>/v1  (API key always required)
rem The Cloudflare tunnel (public https address for the public API only) is switched
rem on and off on the admin page; the last choice is remembered. Closing this window
rem stops everything. Extra options are passed on, e.g.
rem   Start.bat --open          also open the admin page
rem   Start.bat --tunnel        start the tunnel now (not remembered)
rem   Start.bat --no-tunnel     keep the tunnel off this time
setlocal
call "%~dp0_env.bat"
if not exist "%VENV_PY%" (
  echo [X] llmop is not installed yet. Double-click Setup.bat first.
  pause
  exit /b 1
)
title llmop - close this window to stop
"%VENV_PY%" -m llmop serve %*
if errorlevel 1 pause
