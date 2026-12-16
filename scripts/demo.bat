@echo off
rem generate -> simulate (ours + a baseline) -> check -> metrics -> report check -> open the viewer.
rem Usage: scripts\demo.bat [--no-gui]      (run scripts\setup.bat first)
setlocal
cd /d "%~dp0\.."
set "PATH=%CD%\.venv\Scripts;%PATH%"
set "CONFIG=configs\buildings\office_12f_3c.json"
set "OUT=results\runs\demo"
if not exist "%OUT%" mkdir "%OUT%"
python -m elevsim generate --config %CONFIG% --traffic configs\traffic\lunch.json --load 1.2 --duration 600 --out %OUT%\requests.csv || exit /b 1
for %%s in (marginal_cost look_eta) do (
  python -m elevsim simulate --config %CONFIG% --requests %OUT%\requests.csv --strategy %%s --out %OUT%\%%s || exit /b 1
  python -m elevsim check --config %CONFIG% --requests %OUT%\requests.csv --output %OUT%\%%s\output.csv || exit /b 1
  echo == %%s: seconds per passenger
  python -m elevsim metrics --config %CONFIG% --requests %OUT%\requests.csv --output %OUT%\%%s\output.csv || exit /b 1
)
python -m elevsim report --check || echo note: run "elevsim report" to refresh the README
echo Runs in %OUT%\. In the viewer, drop in output.csv + trace.jsonl from one of them.
if "%~1"=="--no-gui" exit /b 0
set "URL=http://localhost:8765/?run=runs/office-lunch"
echo Viewer: %URL%   (Ctrl+C stops the server)
start "" "%URL%"
python -m http.server 8765 --bind 127.0.0.1 -d gui
