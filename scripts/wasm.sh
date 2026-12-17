#!/usr/bin/env bash
# Build gui/elevcore.wasm, the C++ core for the live simulation in the viewer (ADR-0018).
# With emcc on PATH it builds directly; otherwise it runs itself in the pinned official emsdk image.
# Usage: scripts/wasm.sh
set -euo pipefail
EMSDK_IMAGE=emscripten/emsdk:7.0.5
cd "$(dirname "$0")/.."
if command -v emcc >/dev/null 2>&1; then
  emcmake cmake -S . -B build-wasm -DCMAKE_BUILD_TYPE=MinSizeRel -DELEVCORE_TESTS=OFF
  cmake --build build-wasm --target elevcore_wasm
  cp build-wasm/core/elevcore.wasm gui/elevcore.wasm
  echo "wrote gui/elevcore.wasm ($(wc -c < gui/elevcore.wasm) bytes)"
else
  src="$(pwd -W 2>/dev/null || pwd)"  # Git Bash on Windows: a drive path for Docker
  MSYS_NO_PATHCONV=1 docker run --rm -v "$src:/src" -w /src -u "$(id -u):$(id -g)" \
    -e HOME=/tmp "$EMSDK_IMAGE" bash scripts/wasm.sh
fi
