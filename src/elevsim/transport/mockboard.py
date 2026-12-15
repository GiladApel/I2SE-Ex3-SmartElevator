"""Mock board (ADR-0012): a TCP server on the PC around the same C++ protocol handler, so the
whole hardware path runs without a board. Like the board, it keeps one configuration across
connections; `reboot()` forgets it and `close()` drops every connection.

`tamper(msg, reply) -> replies` injects link faults in tests: delay, drop, corrupt or reorder."""

from __future__ import annotations

import contextlib
import json
import socket
import socketserver
import threading
import time
from collections.abc import Callable
from typing import Any

from elevsim import corelib

Tamper = Callable[[dict[str, Any], dict[str, Any]], list[dict[str, Any]]]


class MockBoard:
    def __init__(self, port: int = 0, host: str = "127.0.0.1") -> None:
        self.tamper: Tamper | None = None
        self._lock = threading.Lock()
        self._session = corelib.load().session()
        self._conns: set[socket.socket] = set()
        self._closed = False
        board = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                board._serve(self.connection, self.rfile)

        self._server = socketserver.ThreadingTCPServer((host, port), Handler)
        self._server.daemon_threads = True
        self.port: int = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def _serve(self, conn: socket.socket, rfile: Any) -> None:
        with self._lock:
            if self._closed:
                return
            self._conns.add(conn)
        try:
            for raw in rfile:
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if not line.startswith("{"):
                    continue  # boot noise, as the board's line loop skips it
                for reply in self._answer(line):
                    conn.sendall((json.dumps(reply, separators=(",", ":")) + "\n").encode())
        except OSError:
            pass
        finally:
            with self._lock:
                self._conns.discard(conn)

    def _answer(self, line: str) -> list[dict[str, Any]]:
        started = time.perf_counter()
        with self._lock:
            reply: dict[str, Any] = json.loads(self._session.handle_text(line))
        if reply.get("type") == "allocation":
            reply["compute_us"] = round((time.perf_counter() - started) * 1e6)
        if self.tamper is None:
            return [reply]
        try:
            msg: dict[str, Any] = json.loads(line)
        except ValueError:
            msg = {}
        return self.tamper(msg, reply)

    def reboot(self) -> None:
        with self._lock:
            self._session.close()
            self._session = corelib.load().session()

    def close(self) -> None:
        """Drop every connection at once, as a board losing power does, then stop listening."""
        with self._lock:
            self._closed = True
            for conn in self._conns:
                with contextlib.suppress(OSError):
                    conn.shutdown(socket.SHUT_RDWR)
                conn.close()
        self._server.shutdown()
        self._server.server_close()

    def serve_until_interrupted(self) -> None:
        try:
            self._thread.join()
        except KeyboardInterrupt:
            self.close()
