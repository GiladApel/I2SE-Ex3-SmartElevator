@echo off
rem One-time setup: .venv, the package with its dev tools, pre-commit, and the C++ core.
rem Needs Python 3.12+ and a C++17 compiler: llvm-mingw (winget install MartinStorsjo.LLVM-MinGW.UCRT)
rem or MSVC Build Tools (run from a Developer prompt). Usage: scripts\setup.bat
setlocal
cd /d "%~dp0\.."
where cl >nul 2>nul || where clang++ >nul 2>nul || (
  echo error: no C++ compiler. Install llvm-mingw: winget install MartinStorsjo.LLVM-MinGW.UCRT
  echo then open a new terminal and run scripts\setup.bat again.
  exit /b 2
)
if not exist .venv\Scripts\python.exe (
  py -3 -m venv .venv 2>nul || python -m venv .venv || exit /b 1
)
.venv\Scripts\python -m pip install --upgrade pip || exit /b 1
.venv\Scripts\python -m pip install -e ".[dev]" cmake ninja || exit /b 1
.venv\Scripts\pre-commit install || exit /b 1
set "PATH=%CD%\.venv\Scripts;%PATH%"
call scripts\build_core.bat || exit /b 1
echo setup done. Next: scripts\demo.bat
