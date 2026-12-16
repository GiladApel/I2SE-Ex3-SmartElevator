#!/usr/bin/env bash
# The same gates as CI: core build + doctest, ruff, mypy, pytest with coverage, viewer tests,
# and the generated README/evidence check. Usage: scripts/test.sh
set -euo pipefail
cd "$(dirname "$0")/.."
BIN=.venv/bin
[ -d "$BIN" ] || BIN=.venv/Scripts
export PATH="$PWD/$BIN:$PATH"
bash scripts/build_core.sh
ruff check .
ruff format --check .
mypy
pytest --cov=src
if command -v node >/dev/null; then node --test "gui/tests/*.test.js"; else echo "skip: node not found (viewer tests)"; fi
python -m elevsim report --check
echo "all gates passed"
