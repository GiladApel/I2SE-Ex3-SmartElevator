from __future__ import annotations

from typing import Any, Protocol


class TransportError(Exception):
    """The link failed: disconnected, malformed reply, or process gone."""


class TransportTimeoutError(TransportError):
    """No reply with the expected `seq` within the timeout."""


class Transport(Protocol):
    def call(self, msg: dict[str, Any], timeout_ms: int) -> dict[str, Any]: ...

    def close(self) -> None: ...
