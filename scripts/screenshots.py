"""Screenshots of the replay viewer for GUI PRs: every size and language in one command.

Serves gui/ on a local port and captures it with headless Chrome. Reduced motion and a virtual
time budget let the entry animation finish before the capture (CLAUDE.md, GUI PRs).

    python scripts/screenshots.py [--query "run=runs/office-lunch&t=305"] [--out DIR] [--phone]

--phone adds a 500 px phone width. Its window is tall, so one capture shows the whole page. Chrome
does not open a window narrower than about 500 px (narrower phones need device emulation).

Chrome is found on PATH or in its usual install folders; set CHROME to override.
"""

from __future__ import annotations

import argparse
import functools
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIZES = [(1280, 665), (1366, 768)]
PHONE_SIZES = [(500, 2200)]
LANGS = ["he", "en"]
DEFAULT_QUERY = "run=runs/office-lunch&t=305&req=R41"
CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]


def find_chrome() -> str:
    if os.environ.get("CHROME"):
        return os.environ["CHROME"]
    for name in ("chrome", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    for path in CHROME_PATHS:
        if Path(path).exists():
            return path
    raise SystemExit("Chrome not found: set CHROME to its path")


def plan(
    base_url: str, query: str, out: Path, phone: bool = False
) -> list[tuple[str, Path, tuple[int, int]]]:
    """(url, png path, window size) for every size and language."""
    jobs = []
    for w, h in SIZES + (PHONE_SIZES if phone else []):
        for lang in LANGS:
            url = (
                f"{base_url}/?tour=0&{query}&lang={lang}"
                if query
                else f"{base_url}/?tour=0&lang={lang}"
            )
            jobs.append((url, out / f"viewer-{w}x{h}-{lang}.png", (w, h)))
    return jobs


def chrome_args(
    chrome: str, url: str, png: Path, size: tuple[int, int], profile: Path
) -> list[str]:
    return [
        chrome,
        "--headless=new",
        "--force-prefers-reduced-motion",
        "--hide-scrollbars",
        f"--user-data-dir={profile}",
        f"--window-size={size[0]},{size[1]}",
        "--virtual-time-budget=9000",
        f"--screenshot={png}",
        url,
    ]


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--query", default=DEFAULT_QUERY, help="viewer URL parameters (no lang)")
    ap.add_argument("--out", type=Path, default=ROOT / "build" / "screenshots")
    ap.add_argument("--phone", action="store_true", help="also capture phone widths")
    args = ap.parse_args(argv)
    chrome = find_chrome()
    args.out.mkdir(parents=True, exist_ok=True)
    handler = functools.partial(QuietHandler, directory=str(ROOT / "gui"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with tempfile.TemporaryDirectory() as profile:
            for url, png, size in plan(base, args.query, args.out, args.phone):
                cmd = chrome_args(chrome, url, png, size, Path(profile))
                subprocess.run(cmd, check=True, capture_output=True, timeout=120)
                print(png)
    finally:
        server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
