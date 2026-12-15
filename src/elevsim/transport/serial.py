"""NDJSON over USB serial at 115200 baud: the board's fallback loop (ADR-0012)."""

from __future__ import annotations

import time
from typing import Any

import serial

from elevsim.transport.base import TransportError, TransportTimeoutError, encode, match_reply


class SerialTransport:
    def __init__(self, port: str, baud: int = 115200) -> None:
        try:
            self._port = serial.serial_for_url(port, baudrate=baud, timeout=0.02)
        except (serial.SerialException, ValueError) as exc:
            raise TransportError(f"cannot open {port}: {exc}") from exc
        self._buf = b""

    def call(self, msg: dict[str, Any], timeout_ms: int) -> dict[str, Any]:
        deadline = time.monotonic() + timeout_ms / 1000
        try:
            self._port.write(encode(msg))
            while time.monotonic() < deadline:
                self._buf += self._port.readline()
                if self._buf.endswith(b"\n"):
                    reply = match_reply(self._buf, msg.get("seq"))
                    self._buf = b""
                    if reply is not None:
                        return reply
        except serial.SerialException as exc:
            raise TransportError(f"serial link failed: {exc}") from exc
        raise TransportTimeoutError(f"no reply in {timeout_ms} ms")

    def close(self) -> None:
        self._port.close()
