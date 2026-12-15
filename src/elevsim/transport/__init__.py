"""Transports for the PC <-> board protocol (ADR-0012). All implement `Transport`."""

from __future__ import annotations

import re
from pathlib import Path

from elevsim.transport.base import Transport, TransportError, TransportTimeoutError
from elevsim.transport.loopback import LoopbackTransport
from elevsim.transport.mockboard import MockBoard
from elevsim.transport.process import SubprocessTransport, host_command
from elevsim.transport.serial import SerialTransport
from elevsim.transport.tcp import DEFAULT_PORT, TcpTransport

__all__ = [
    "LoopbackTransport",
    "SerialTransport",
    "SubprocessTransport",
    "TcpTransport",
    "Transport",
    "TransportError",
    "TransportTimeoutError",
    "host_command",
    "open_transport",
]

URI = re.compile(
    r"^(loopback|host(:(?P<host>.+))?|mock(:(?P<mock>\d+))?"
    r"|tcp:(?P<tcp>[^:]+)(:(?P<tport>\d+))?|serial:(?P<serial>.+))$"
)
URI_FORMS = "loopback, host[:PATH], mock[:PORT], tcp:HOST[:PORT] or serial:PORT"


class MockTransport(TcpTransport):
    """TCP to a mock board started for this link; closing the link stops the board."""

    def __init__(self, port: int, connect_timeout_ms: int) -> None:
        self.board = MockBoard(port)
        super().__init__("127.0.0.1", self.board.port, connect_timeout_ms)

    def close(self) -> None:
        super().close()
        self.board.close()


def open_transport(uri: str, connect_timeout_ms: int = 2000) -> Transport:
    m = URI.match(uri)
    if m is None:
        raise ValueError(f"bad remote URI {uri!r}: expected {URI_FORMS}")
    if uri == "loopback":
        return LoopbackTransport()
    if uri.startswith("host"):
        argv = host_command(Path(m["host"]) if m["host"] else None)
        if argv is None:
            raise ValueError("remote URI host: elevcore_host is not built (cmake --build)")
        return SubprocessTransport(argv)
    if uri.startswith("mock"):
        return MockTransport(int(m["mock"] or 0), connect_timeout_ms)
    if m["tcp"]:
        return TcpTransport(m["tcp"], int(m["tport"] or DEFAULT_PORT), connect_timeout_ms)
    return SerialTransport(m["serial"])
