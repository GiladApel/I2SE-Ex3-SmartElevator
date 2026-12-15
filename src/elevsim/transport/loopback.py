"""In-process transport: the C++ protocol handler through the C ABI, as JSON text both ways."""

from __future__ import annotations

import json
from typing import Any

from elevsim import corelib


class LoopbackTransport:
    def __init__(self) -> None:
        self._session = corelib.load().session()

    def call(self, msg: dict[str, Any], timeout_ms: int) -> dict[str, Any]:
        reply: dict[str, Any] = json.loads(self._session.handle_text(json.dumps(msg)))
        return reply

    def close(self) -> None:
        self._session.close()
