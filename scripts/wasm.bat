@echo off
rem Build gui\elevcore.wasm (ADR-0018) in the pinned official emsdk image. Needs Docker Desktop.
docker run --rm -v "%~dp0..:/src" -w /src emscripten/emsdk:7.0.5 bash scripts/wasm.sh
