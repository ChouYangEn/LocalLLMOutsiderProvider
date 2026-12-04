@echo off
rem Encrypted mode, on a computer that runs ONLY the decryptor (next to the LLM server).
rem (The decryptor used to be called "worker"; this file keeps its old name.)
rem If the model runs on the same computer as the node, do not use this: Start.bat
rem already runs a built-in decryptor (switch it on in the admin page > Connection).
rem
rem First time:  1. this file creates the decryptor keys and data\llmop_home\worker\config.json
rem                 (for LM Studio etc. edit "backends" there, or run once:
rem                  python\python.exe -m llmop decryptor init --backend-type lmstudio
rem                    --backend-url http://127.0.0.1:1234 --gateway-url wss://<api-host>/<secret>/worker/ws)
rem              2. in the node's admin page: Settings > Decryptor > add, copy the code, then
rem                 Start-Worker.bat --reg-token llmop_reg_...
rem Later:       double-click. The key_id printed below is the fingerprint clients pin.
setlocal
call "%~dp0_env.bat" || exit /b 1
if not exist "%LLMOP_HOME%\worker\keys.json" (
  "%PY%" -m llmop decryptor init
  if errorlevel 1 goto :fail
  echo.
  echo Now edit %LLMOP_HOME%\worker\config.json ^(gateway_url and backends^), then run this file again
  echo with:  Start-Worker.bat --reg-token llmop_reg_...
  start "" notepad "%LLMOP_HOME%\worker\config.json"
  pause
  exit /b 0
)
title llmop decryptor - close this window to stop
"%PY%" -m llmop decryptor run %*
if errorlevel 1 goto :fail
exit /b 0
:fail
pause
exit /b 1
