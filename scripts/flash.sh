#!/usr/bin/env sh
# Flash the board over USB: scripts/flash.sh /dev/ttyUSB0   (docs/FLASHING.md)
set -eu
if [ $# -ne 1 ]; then
  echo "usage: scripts/flash.sh PORT" >&2
  exit 2
fi
cd "$(dirname "$0")/.."
PIO=pio
[ -x .venv/bin/pio ] && PIO=.venv/bin/pio
[ -f firmware/include/secrets.h ] || echo "note: no firmware/include/secrets.h, the board will run the serial loop only"
exec "$PIO" run -d firmware -e esp32dev -t upload --upload-port "$1"
