@echo off
rem Build the C++ core for the PC (ADR-0003): build\core\elevcore.dll + elevcore_host.exe, then
rem run its doctest suite. Needs CMake + Ninja (pip install cmake ninja) and a C++17 compiler:
rem MSVC (run from a Developer prompt) or llvm-mingw (winget install MartinStorsjo.LLVM-MinGW.UCRT).
setlocal
cd /d "%~dp0\.."
where cl >nul 2>nul || set CXX=clang++
cmake --preset default || exit /b 1
cmake --build --preset default || exit /b 1
ctest --preset default || exit /b 1
