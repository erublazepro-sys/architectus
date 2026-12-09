@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "PY="
if exist "venv\Scripts\pythonw.exe" set "PY=venv\Scripts\pythonw.exe"
if not defined PY if exist ".venv\Scripts\pythonw.exe" set "PY=.venv\Scripts\pythonw.exe"
if not defined PY (
    where pythonw >nul 2>&1
    if not errorlevel 1 set "PY=pythonw"
)

if defined PY (
    start "" "%PY%" "metaphor_cards.py"
    exit /b 0
)

where python >nul 2>&1
if errorlevel 1 (
    echo [Ошибка] Python не найден в системе.
    pause
    exit /b 1
)

python "metaphor_cards.py"
if errorlevel 1 (
    echo.
    echo [Ошибка] Приложение закрылось с ошибкой. Проверь, установлен ли PyQt6:
    echo pip install PyQt6
    pause
)