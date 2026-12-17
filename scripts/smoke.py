"""Browser smoke test of the Live tab (ADR-0018): headless Chrome opens the viewer on the 6-car
office with a comparison and a car out of service, and the page must show a running simulation
without a script error. Needs gui/elevcore.wasm (scripts/wasm.sh).

    python scripts/smoke.py
"""

from __future__ import annotations

import functools
import re
import subprocess
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from screenshots import ROOT, QuietHandler, find_chrome

QUERY = "tab=live&tour=0&lt=240&lc=look_eta&lx=2@120&lang=en"


def text_of(dom: str, element_id: str) -> str:
    m = re.search(rf'id="{element_id}"[^>]*>([^<]*)<', dom)
    return m.group(1) if m else ""


def main() -> int:
    if not (ROOT / "gui" / "elevcore.wasm").exists():
        print("gui/elevcore.wasm is missing: run scripts/wasm.sh")
        return 1
    handler = functools.partial(QuietHandler, directory=str(ROOT / "gui"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/?{QUERY}"
    try:
        with tempfile.TemporaryDirectory() as profile:
            done = subprocess.run(
                [find_chrome(), "--headless=new", "--no-sandbox", "--disable-gpu",
                 f"--user-data-dir={profile}", "--window-size=1280,665",
                 "--enable-logging=stderr", "--v=0", "--virtual-time-budget=15000",
                 "--dump-dom", url],
                capture_output=True, text=True, timeout=180, check=False,
            )  # fmt: skip
    finally:
        server.shutdown()
    dom = done.stdout
    errors = [line for line in done.stderr.splitlines() if "CONSOLE" in line and "Uncaught" in line]
    checks = {
        "no script errors": not errors,
        "the Live tab is open": 'data-tab="live" aria-selected="true"' in dom,
        "two buildings side by side": 'class="stage split"' in dom,
        "passengers delivered": int(text_of(dom, "m-wins") or 0) > 0,
        "the baseline's numbers": "First arrival" in text_of(dom, "m-wins-sub"),
        "a car out of service": "E3" in text_of(dom, "live-status"),
        "the clock ran": text_of(dom, "clock") >= "04:00",
    }
    for name, ok in checks.items():
        print(f"{'ok  ' if ok else 'FAIL'} {name}")
    for line in errors:
        print(line)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
