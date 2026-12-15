"""Parity: the Python reference's committed answers == the C++ core in process (ctypes) == the
native host over a pipe (the board's NDJSON loop). TESTING.md section 4."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from elevsim.provenance import core_hash
from elevsim.transport import LoopbackTransport, SubprocessTransport, host_command
from tests.parity.golden import SETS, STRATEGIES, build, path

FILES = [path(n, s) for s in STRATEGIES for n in SETS]
TIMEOUT_MS = 10_000


def load(p: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(p.read_text("utf-8"))
    return data


@pytest.mark.parametrize("vectors", FILES, ids=[p.stem for p in FILES])
def test_vectors_are_up_to_date(vectors: Path) -> None:
    data = load(vectors)
    assert data == build(*vectors.stem.split("__")[::-1]), "run: python -m tests.parity.golden"


@pytest.fixture(params=["ctypes", "host"])
def target(request: pytest.FixtureRequest) -> Iterator[LoopbackTransport | SubprocessTransport]:
    if request.param == "ctypes":
        t: LoopbackTransport | SubprocessTransport = LoopbackTransport()
    else:
        argv = host_command()
        if argv is None:
            pytest.fail("elevcore_host not built: scripts/build_core")
        t = SubprocessTransport(argv)
    yield t
    t.close()


@pytest.mark.parametrize("vectors", FILES, ids=[p.stem for p in FILES])
def test_core_matches_reference(
    target: LoopbackTransport | SubprocessTransport, vectors: Path
) -> None:
    data = load(vectors)
    assert target.call(data["configure"], TIMEOUT_MS)["type"] == "configure_ok"
    mismatches = []
    for case in data["cases"]:
        reply = target.call(case["msg"], TIMEOUT_MS)
        got = {"elevator_id": reply["response"]["elevator_id"], "costs_ms": reply["costs_ms"]}
        if got != case["expect"]:
            mismatches.append((case["msg"]["request"]["request_id"], case["expect"], got))
    assert mismatches == []
    assert len(data["cases"]) >= 60


def test_host_reports_core_hash_and_survives_noise() -> None:
    argv = host_command()
    if argv is None:
        pytest.fail("elevcore_host not built: scripts/build_core")
    t = SubprocessTransport(argv)
    try:
        assert t.call({"v": 1, "type": "hello", "seq": 1}, TIMEOUT_MS)["core_hash"] == core_hash()
        assert t._proc.stdin is not None
        t._proc.stdin.write("boot noise, not JSON\n")
        assert t.call({"v": 2, "type": "hello", "seq": 2}, TIMEOUT_MS)["code"] == "bad_message"
        assert t.call({"v": 1, "type": "hello", "seq": 3}, TIMEOUT_MS)["type"] == "hello_ok"
        big = {"v": 1, "type": "hello", "seq": 0, "pad": "x" * 40_000}  # the board's line cap
        assert t.call(big, TIMEOUT_MS)["code"] == "too_large"
        assert t.call({"v": 1, "type": "hello", "seq": 4}, TIMEOUT_MS)["type"] == "hello_ok"
    finally:
        t.close()
