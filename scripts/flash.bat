@echo off
rem Flash the board over USB: scripts\flash.bat COM5   (docs/FLASHING.md)
if "%~1"=="" (
  echo usage: scripts\flash.bat COMx
  exit /b 2
)
pushd "%~dp0.."
set "PIO=pio"
if exist ".venv\Scripts\pio.exe" set "PIO=.venv\Scripts\pio.exe"
if not exist "firmware\include\secrets.h" echo note: no firmware\include\secrets.h, the board will run the serial loop only
"%PIO%" run -d firmware -e esp32dev -t upload --upload-port %1
set "RC=%ERRORLEVEL%"
popd
exit /b %RC%
