#!/usr/bin/env bash
# One-time setup: .venv, the package with its dev tools, pre-commit, and the C++ core.
# Needs Python 3.12+ and a C++17 compiler (GCC or Clang). Usage: scripts/setup.sh
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
[ -d .venv ] || "$PY" -m venv .venv
BIN=.venv/bin
[ -d "$BIN" ] || BIN=.venv/Scripts
"$BIN/python" -m pip install --upgrade pip
"$BIN/python" -m pip install -e ".[dev]" cmake ninja
"$BIN/pre-commit" install
PATH="$PWD/$BIN:$PATH" bash scripts/build_core.sh
echo "setup done. Next: scripts/demo.sh"
