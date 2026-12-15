#!/usr/bin/env bash
# Build the C++ core for the PC (ADR-0003): build/core/{libelevcore.so|elevcore.dll, elevcore_host}
# and run its doctest suite. Usage: scripts/build_core.sh [preset]   (default | sanitize | coverage)
set -euo pipefail
cd "$(dirname "$0")/.."
PRESET="${1:-default}"
cmake --preset "$PRESET"
cmake --build --preset "$PRESET"
ctest --preset "$PRESET"
