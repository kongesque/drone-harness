@echo off
rem Runs the local-model evaluation. Double-click it, or run it again to go on after a stop.
rem Guide: docs\evaluation.md
setlocal
cd /d "%~dp0.."
set PYTHONUTF8=1

where uv >nul 2>nul
if errorlevel 1 (
  echo uv is not installed. Open PowerShell and run:
  echo   winget install --id=astral-sh.uv -e
  echo Then close this window and start this file again.
  pause
  exit /b 1
)
where ollama >nul 2>nul
if errorlevel 1 (
  echo Ollama is not installed. Get it from https://ollama.com/download/windows
  echo Then close this window and start this file again.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" uv venv --python 3.12 .venv
if errorlevel 1 goto failed
uv pip install --quiet --python ".venv\Scripts\python.exe" -e .
if errorlevel 1 goto failed

".venv\Scripts\python.exe" -m drone_harness.eval models %*
if errorlevel 1 goto failed
echo.
echo Finished. Send the results-....zip files in server\runtime\models
pause
exit /b 0

:failed
echo.
echo It did not finish. Read the PROBLEM lines above. Running this file again goes on where it stopped.
pause
exit /b 1
