@echo off
rem The same gates as CI: core build + doctest, ruff, mypy, pytest with coverage, viewer tests,
rem and the generated README/evidence check. Usage: scripts\test.bat
setlocal
cd /d "%~dp0\.."
set "PATH=%CD%\.venv\Scripts;%PATH%"
call scripts\build_core.bat || exit /b 1
ruff check . || exit /b 1
ruff format --check . || exit /b 1
mypy || exit /b 1
pytest --cov=src || exit /b 1
where node >nul 2>nul && (node --test "gui/tests/*.test.js" || exit /b 1) || echo skip: node not found (viewer tests)
python -m elevsim report --check || exit /b 1
echo all gates passed
