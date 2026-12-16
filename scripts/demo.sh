#!/usr/bin/env bash
# generate -> simulate (ours + a baseline) -> check -> metrics -> report check -> open the viewer.
# Usage: scripts/demo.sh [--no-gui]      (run scripts/setup.sh first)
set -euo pipefail
cd "$(dirname "$0")/.."
BIN=.venv/bin
[ -d "$BIN" ] || BIN=.venv/Scripts
export PATH="$PWD/$BIN:$PATH"
CONFIG=configs/buildings/office_12f_3c.json
OUT=results/runs/demo
mkdir -p "$OUT"
python -m elevsim generate --config "$CONFIG" --traffic configs/traffic/lunch.json --load 1.2 \
  --duration 600 --out "$OUT/requests.csv"
for s in marginal_cost look_eta; do
  python -m elevsim simulate --config "$CONFIG" --requests "$OUT/requests.csv" --strategy "$s" \
    --out "$OUT/$s"
  python -m elevsim check --config "$CONFIG" --requests "$OUT/requests.csv" --output "$OUT/$s/output.csv"
  echo "== $s: seconds per passenger"
  python -m elevsim metrics --config "$CONFIG" --requests "$OUT/requests.csv" --output "$OUT/$s/output.csv"
done
python -m elevsim report --check || echo "note: run 'elevsim report' to refresh the README"
echo "Runs in $OUT/. In the viewer, drop in output.csv + trace.jsonl from one of them."
[ "${1:-}" = "--no-gui" ] && exit 0
URL="http://localhost:8765/?run=runs/office-lunch&lang=en"
echo "Viewer: $URL   (Ctrl+C stops the server)"
( sleep 1; (command -v xdg-open >/dev/null && xdg-open "$URL") || (command -v open >/dev/null && open "$URL") || true ) &
python -m http.server 8765 --bind 127.0.0.1 -d gui
