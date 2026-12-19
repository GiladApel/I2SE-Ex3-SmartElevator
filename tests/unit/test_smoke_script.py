"""scripts/smoke.py: the DevTools frames it sends and reads, and what each case waits for."""

from __future__ import annotations

import io
import runpy
from typing import Any

import pytest

from tests.helpers import REPO

SCRIPT: dict[str, Any] = runpy.run_path(str(REPO / "scripts" / "smoke.py"))


def unmask(frame: bytes) -> tuple[int, bytes]:
    """Decode one client frame the way a server does: (first byte, payload)."""
    n, at = frame[1] & 0x7F, 2
    if n == 126:
        n, at = int.from_bytes(frame[2:4], "big"), 4
    elif n == 127:
        n, at = int.from_bytes(frame[2:10], "big"), 10
    assert frame[1] & 0x80, "a client frame must be masked"
    mask, body = frame[at : at + 4], frame[at + 4 :]
    assert len(body) == n
    return frame[0], bytes(b ^ mask[i % 4] for i, b in enumerate(body))


@pytest.mark.parametrize("size", [0, 125, 126, 65535, 65536])
def test_client_frames_are_masked_final_text_frames(size: int) -> None:
    payload = bytes(i % 251 for i in range(size))
    first, body = unmask(SCRIPT["encode_frame"](payload))
    assert first == 0x81 and body == payload


def server_frame(payload: bytes, *, fin: bool = True, op: int = 1) -> bytes:
    n = len(payload)
    if n < 126:
        size = bytes([n])
    elif n < 1 << 16:
        size = bytes([126]) + n.to_bytes(2, "big")
    else:
        size = bytes([127]) + n.to_bytes(8, "big")
    return bytes([(0x80 if fin else 0) | op]) + size + payload


@pytest.mark.parametrize("size", [5, 126, 70000])
def test_server_frames_of_every_length_are_read(size: int) -> None:
    payload = b"x" * size
    assert SCRIPT["read_message"](io.BytesIO(server_frame(payload))) == payload


def test_a_fragmented_message_is_joined() -> None:
    stream = io.BytesIO(server_frame(b"ab", fin=False) + server_frame(b"cd", fin=True, op=0))
    assert SCRIPT["read_message"](stream) == b"abcd"


def test_a_closed_connection_is_an_error() -> None:
    with pytest.raises(ConnectionError):
        SCRIPT["read_message"](io.BytesIO(b""))
    with pytest.raises(ConnectionError):
        SCRIPT["read_message"](io.BytesIO(server_frame(b"", op=8)))


def test_each_case_waits_for_what_its_checks_read() -> None:
    cases = SCRIPT["CASES"]
    assert list(cases) == ["running", "stopped", "overload"]
    assert "m-wins" in cases["running"][1] and "clock" in cases["running"][1]
    for name in ("stopped", "overload"):
        assert "stop-a" in cases[name][1]
