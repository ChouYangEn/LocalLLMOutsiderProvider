@echo off
rem The one start command: starts llmop and opens the admin page http://127.0.0.1:8781/
rem   admin page + local /v1   http://127.0.0.1:8781  (this computer only, always on)
rem   public API               http://127.0.0.1:8782/<secret>/v1  (API key always required)
rem Switch the Cloudflare tunnel (public https address) on the admin page; the choice
rem is remembered. "Start.bat --tunnel" turns it on now. Closing this window stops everything.
setlocal
call "%~dp0_env.bat" || exit /b 1
call "%~dp0_first_run.bat" || exit /b 1
title llmop node - close this window to stop
"%PY%" -m llmop serve --open %*
if errorlevel 1 pause
