"""Browser smoke test of the Live tab (ADR-0018), in headless Chrome, without a script error:
- the 6-car office with a comparison and a car out of service shows a running simulation;
- the 12-floor office at three times the evening rate, where the retry guard ends the run, stops
  the clock there, disables play and offers Start over;
- the 21-floor office at three times the morning rate, where the queue only grows, stops at the
  page's overload cap with its own banner.
Needs gui/elevcore.wasm (scripts/wasm.sh).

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

RUNNING = "tab=live&tour=0&lt=240&lc=look_eta&lx=2@120&lang=en"
# The guard stops our method at 35:43 on this traffic (seed 0): open just after it.
STOPPED = "tab=live&tour=0&lb=1&lp=down_peak&lr=3&lk=0&lt=2150&lang=en"
# Nobody is turned away here; the queue passes the cap before 20:00.
OVERLOAD = "tab=live&tour=0&lp=up_peak&lr=3&lk=0&lt=1200&lang=en"


def text_of(dom: str, element_id: str) -> str:
    m = re.search(rf'id="{element_id}"[^>]*>([^<]*)<', dom)
    return m.group(1) if m else ""


def tag_of(dom: str, element_id: str) -> str:
    m = re.search(rf'<[^>]*id="{element_id}"[^>]*>', dom)
    return m.group(0) if m else ""


def render(port: int, query: str) -> tuple[str, list[str]]:
    url = f"http://127.0.0.1:{port}/?{query}"
    with tempfile.TemporaryDirectory() as profile:
        done = subprocess.run(
            [find_chrome(), "--headless=new", "--no-sandbox", "--disable-gpu",
             f"--user-data-dir={profile}", "--window-size=1280,665",
             "--enable-logging=stderr", "--v=0", "--virtual-time-budget=15000",
             "--dump-dom", url],
            capture_output=True, text=True, timeout=180, check=False,
        )  # fmt: skip
    errors = [line for line in done.stderr.splitlines() if "CONSOLE" in line and "Uncaught" in line]
    return done.stdout, errors


def main() -> int:
    if not (ROOT / "gui" / "elevcore.wasm").exists():
        print("gui/elevcore.wasm is missing: run scripts/wasm.sh")
        return 1
    handler = functools.partial(QuietHandler, directory=str(ROOT / "gui"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        dom, errors = render(port, RUNNING)
        stop_dom, stop_errors = render(port, STOPPED)
        over_dom, over_errors = render(port, OVERLOAD)
    finally:
        server.shutdown()
    checks = {
        "no script errors": not errors and not stop_errors and not over_errors,
        "the Live tab is open": 'data-tab="live" aria-selected="true"' in dom,
        "two buildings side by side": 'class="stage split"' in dom,
        "passengers delivered": int(text_of(dom, "m-wins") or 0) > 0,
        "the baseline's numbers": "First arrival" in text_of(dom, "m-wins-sub"),
        "a car out of service": "E3" in text_of(dom, "live-status"),
        "the clock ran": text_of(dom, "clock") >= "04:00",
        "no stop banner while running": " hidden" in tag_of(dom, "stop-a"),
        "play and pause work": "disabled" not in tag_of(dom, "play"),
        "a stopped run shows Start over": "hidden" not in tag_of(stop_dom, "stop-a")
        and "Start over" in stop_dom,
        "its clock stops where it stopped": text_of(stop_dom, "clock") == "35:43",
        "play is disabled": "disabled" in tag_of(stop_dom, "play"),
        "an overloaded run stops at the cap": "hidden" not in tag_of(over_dom, "stop-a")
        and "people are waiting" in over_dom,
    }
    for name, ok in checks.items():
        print(f"{'ok  ' if ok else 'FAIL'} {name}")
    for line in errors + stop_errors + over_errors:
        print(line)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
