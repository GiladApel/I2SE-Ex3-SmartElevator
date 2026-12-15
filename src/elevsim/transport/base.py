from __future__ import annotations

import json
from typing import Any, Protocol


class TransportError(OSError):
    """The link failed: disconnected, malformed reply, or process gone."""


class TransportTimeoutError(TransportError):
    """No reply with the expected `seq` within the timeout."""


class Transport(Protocol):
    def call(self, msg: dict[str, Any], timeout_ms: int) -> dict[str, Any]: ...

    def close(self) -> None: ...


def encode(msg: dict[str, Any]) -> bytes:
    return (json.dumps(msg, separators=(",", ":")) + "\n").encode("utf-8")


def match_reply(line: bytes, seq: object) -> dict[str, Any] | None:
    """The reply on this line if it answers `seq`. Noise and stale replies give None."""
    try:
        reply = json.loads(line)
    except ValueError:
        return None
    if isinstance(reply, dict) and reply.get("seq") == seq:
        return reply
    return None
