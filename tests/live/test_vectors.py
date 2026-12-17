"""The committed random-stream vectors (gui/tests/fixtures/random.json) are what Python draws on
this platform; node --test checks the browser against the same file (ADR-0018)."""

from __future__ import annotations

import json

from tests.live.vectors import FIXTURE, build


def test_random_vectors_match_python_here() -> None:
    assert json.loads(FIXTURE.read_text("utf-8")) == build(), "run: python -m tests.live.vectors"
