@echo off
setlocal
cd /d "%~dp0"

if exist "%~dp0.venv\Scripts\pdfbench.exe" (
  "%~dp0.venv\Scripts\pdfbench.exe" %*
  exit /b %ERRORLEVEL%
)

if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" -m pdfbench %*
  exit /b %ERRORLEVEL%
)

echo [pdfbench] Не найден .venv. Сначала: py -3.12 -m venv .venv ^&^& .venv\Scripts\pip install -e ".[dev]"
exit /b 1
