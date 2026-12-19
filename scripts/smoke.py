"""Browser smoke test of the Live tab (ADR-0018), in headless Chrome, without a script error:
- the 6-car office with a comparison and a car out of service shows a running simulation;
- the 12-floor office at three times the evening rate, where the retry guard ends the run, stops
  the clock there, disables play and offers Start over;
- the 21-floor office at three times the morning rate, where the queue only grows, stops at the
  page's overload cap with its own banner.
Each page is driven over the DevTools protocol and read once its numbers are on screen (or after
WAIT_S), so a slow machine cannot catch it before the core has loaded.
Needs gui/elevcore.wasm (scripts/wasm.sh).

    python scripts/smoke.py
"""

from __future__ import annotations

import base64
import functools
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import IO, Any
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from screenshots import ROOT, QuietHandler, find_chrome

WAIT_S = 90.0


def _id(element_id: str) -> str:
    return f"document.getElementById('{element_id}')"


# Each case: its query, and the condition (in the page) under which its checks can be read.
CASES = {
    "running": (
        "tab=live&tour=0&lt=240&lc=look_eta&lx=2@120&lang=en",
        rf"/^\d+$/.test({_id('m-wins')}.textContent) && {_id('clock')}.textContent >= '04:00'",
    ),
    # The guard stops our method at 35:43 on this traffic (seed 0): open just after it.
    "stopped": (
        "tab=live&tour=0&lb=1&lp=down_peak&lr=3&lk=0&lt=2150&lang=en",
        f"!{_id('stop-a')}.hidden && {_id('play')}.disabled",
    ),
    # Nobody is turned away here; the queue passes the cap before 20:00.
    "overload": (
        "tab=live&tour=0&lp=up_peak&lr=3&lk=0&lt=1200&lang=en",
        f"!{_id('stop-a')}.hidden",
    ),
}


def encode_frame(payload: bytes) -> bytes:
    """One final text frame, masked as a client must send it (RFC 6455)."""
    n = len(payload)
    if n < 126:
        head = bytes([0x81, 0x80 | n])
    elif n < 1 << 16:
        head = bytes([0x81, 0x80 | 126]) + n.to_bytes(2, "big")
    else:
        head = bytes([0x81, 0x80 | 127]) + n.to_bytes(8, "big")
    mask = os.urandom(4)
    return head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload))


def read_exact(stream: IO[bytes], n: int) -> bytes:
    data = stream.read(n)
    if data is None or len(data) < n:
        raise ConnectionError("DevTools closed the connection")
    return data


def read_message(stream: IO[bytes]) -> bytes:
    """One whole message from the browser, joining its fragments."""
    data = b""
    while True:
        b0, b1 = read_exact(stream, 2)
        n = b1 & 0x7F
        if n == 126:
            n = int.from_bytes(read_exact(stream, 2), "big")
        elif n == 127:
            n = int.from_bytes(read_exact(stream, 8), "big")
        payload = read_exact(stream, n)
        if b0 & 0x0F == 0x8:
            raise ConnectionError("DevTools closed the connection")
        data += payload
        if b0 & 0x80:
            return data


class DevTools:
    """A minimal DevTools client: commands in order, events kept for later."""

    def __init__(self, ws_url: str) -> None:
        url = urlsplit(ws_url)
        self.sock = socket.create_connection((url.hostname, url.port), timeout=WAIT_S)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(
            f"GET {url.path} HTTP/1.1\r\nHost: {url.netloc}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            .encode()
        )  # fmt: skip
        self.stream = self.sock.makefile("rb")
        if b" 101 " not in self.stream.readline():
            raise ConnectionError("DevTools refused the WebSocket upgrade")
        while self.stream.readline() not in (b"\r\n", b""):
            pass
        self.last_id = 0
        self.events: list[dict[str, Any]] = []

    def call(self, method: str, **params: Any) -> dict[str, Any]:
        self.last_id += 1
        message = {"id": self.last_id, "method": method, "params": params}
        self.sock.sendall(encode_frame(json.dumps(message).encode()))
        while True:
            reply: dict[str, Any] = json.loads(read_message(self.stream))
            if reply.get("id") != self.last_id:
                self.events.append(reply)
            elif "error" in reply:
                raise RuntimeError(f"{method}: {reply['error']}")
            else:
                return dict(reply.get("result", {}))

    def evaluate(self, expression: str) -> Any:
        result = self.call("Runtime.evaluate", expression=expression, returnByValue=True)
        return result.get("result", {}).get("value")

    def errors(self) -> list[str]:
        out = []
        for event in self.events:
            if event.get("method") == "Runtime.exceptionThrown":
                details = event["params"]["exceptionDetails"]
                out.append(details.get("exception", {}).get("description") or details["text"])
        return out

    def close(self) -> None:
        self.sock.close()


def page_socket(profile: Path, deadline: float) -> str:
    port_file = profile / "DevToolsActivePort"
    while not port_file.exists() or not port_file.read_text().strip():
        if time.monotonic() > deadline:
            raise TimeoutError("Chrome did not open its DevTools port")
        time.sleep(0.1)
    port = port_file.read_text().split()[0]
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=10) as res:
        targets = json.load(res)
    return str(next(t["webSocketDebuggerUrl"] for t in targets if t["type"] == "page"))


def render(port: int, query: str, ready: str) -> tuple[str, list[str], float]:
    """The DOM once `ready` holds (or after WAIT_S), the uncaught errors and the seconds taken."""
    url = f"http://127.0.0.1:{port}/?{query}"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        chrome = subprocess.Popen(
            [find_chrome(), "--headless=new", "--no-sandbox", "--disable-gpu",
             f"--user-data-dir={profile}", "--window-size=1280,665",
             "--remote-debugging-port=0", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )  # fmt: skip
        try:
            start = time.monotonic()
            tools = DevTools(page_socket(Path(profile), start + 30))
            tools.call("Runtime.enable")
            tools.call("Page.navigate", url=url)
            # Until the page has loaded, its elements are missing: count that as not ready.
            probe = f"(() => {{ try {{ return {ready}; }} catch {{ return false; }} }})()"
            while not tools.evaluate(probe):
                if time.monotonic() - start > WAIT_S:
                    break
                time.sleep(0.25)
            took = time.monotonic() - start
            dom = str(tools.evaluate("document.documentElement.outerHTML"))
            errors = tools.errors()
            tools.close()
        finally:
            chrome.terminate()
            chrome.wait(timeout=30)
    return dom, errors, took


def text_of(dom: str, element_id: str) -> str:
    m = re.search(rf'id="{element_id}"[^>]*>([^<]*)<', dom)
    return m.group(1) if m else ""


def tag_of(dom: str, element_id: str) -> str:
    m = re.search(rf'<[^>]*id="{element_id}"[^>]*>', dom)
    return m.group(0) if m else ""


def number(text: str) -> int:
    return int(text) if text.isdigit() else 0


def main() -> int:
    if not (ROOT / "gui" / "elevcore.wasm").exists():
        print("gui/elevcore.wasm is missing: run scripts/wasm.sh")
        return 1
    handler = functools.partial(QuietHandler, directory=str(ROOT / "gui"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    pages: dict[str, str] = {}
    errors: list[str] = []
    try:
        for name, (query, ready) in CASES.items():
            pages[name], page_errors, took = render(port, query, ready)
            errors += page_errors
            print(f"     {name}: read after {took:.1f} s")
    finally:
        server.shutdown()
    dom, stop_dom, over_dom = pages["running"], pages["stopped"], pages["overload"]
    checks = {
        "no script errors": not errors,
        "the Live tab is open": 'data-tab="live" aria-selected="true"' in dom,
        "two buildings side by side": 'class="stage split"' in dom,
        "passengers delivered": number(text_of(dom, "m-wins")) > 0,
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
    for line in errors:
        print(line)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
