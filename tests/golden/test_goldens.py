"""Byte-exact golden outputs (TESTING.md section 1). Identical on Linux and Windows."""

from __future__ import annotations

from pathlib import Path

import pytest

from elevsim.cli import main
from tests.helpers import BUILDINGS, GOLDEN

CASES = [
    ("contract_example", "example_std0.json", "round_robin"),
    ("hand_4x2", "hand_4x2.json", "round_robin"),
]


@pytest.mark.parametrize(("case", "config", "strategy"), CASES, ids=[c[0] for c in CASES])
def test_golden(tmp_path: Path, case: str, config: str, strategy: str) -> None:
    code = main(
        [
            "simulate",
            "--config",
            str(BUILDINGS / config),
            "--requests",
            str(GOLDEN / case / "requests.csv"),
            "--strategy",
            strategy,
            "--out",
            str(tmp_path),
        ]
    )
    assert code == 0
    expected = (GOLDEN / case / f"expected_{strategy}.csv").read_bytes()
    assert (tmp_path / "output.csv").read_bytes() == expected
