"""NDJSON over TCP: the board's WiFi server on port 4242, or the mock board (ADR-0012)."""

from __future__ import annotations

import socket
import time
from typing import Any

from elevsim.transport.base import TransportError, TransportTimeoutError, encode, match_reply

DEFAULT_PORT = 4242


class TcpTransport:
    """Connects lazily and again after a drop, so a rebooted board is picked up by the next
    call (and then answers `unknown_config`)."""

    def __init__(self, host: str, port: int = DEFAULT_PORT, connect_timeout_ms: int = 2000) -> None:
        self._addr = (host, port)
        self._connect_s = connect_timeout_ms / 1000
        self._sock: socket.socket | None = None
        self._buf = b""

    def _connect(self) -> socket.socket:
        try:
            sock = socket.create_connection(self._addr, timeout=self._connect_s)
        except OSError as exc:
            raise TransportError(
                f"cannot connect to {self._addr[0]}:{self._addr[1]}: {exc}"
            ) from exc
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._sock, self._buf = sock, b""
        return sock

    def call(self, msg: dict[str, Any], timeout_ms: int) -> dict[str, Any]:
        sock = self._sock or self._connect()
        deadline = time.monotonic() + timeout_ms / 1000
        try:
            sock.sendall(encode(msg))
            while True:
                while b"\n" not in self._buf:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        raise TimeoutError
                    sock.settimeout(left)
                    chunk = sock.recv(65536)
                    if not chunk:
                        raise ConnectionResetError("the board closed the connection")
                    self._buf += chunk
                line, _, self._buf = self._buf.partition(b"\n")
                reply = match_reply(line, msg.get("seq"))
                if reply is not None:
                    return reply
        except TimeoutError as exc:
            raise TransportTimeoutError(f"no reply in {timeout_ms} ms") from exc
        except OSError as exc:
            self._drop()
            raise TransportError(f"disconnected: {exc}") from exc

    def _drop(self) -> None:
        if self._sock is not None:
            self._sock.close()
            self._sock = None

    def close(self) -> None:
        self._drop()
