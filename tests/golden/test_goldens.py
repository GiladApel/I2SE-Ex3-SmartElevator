"""Byte-exact golden outputs (TESTING.md section 1). Identical on Linux and Windows."""

from __future__ import annotations

from pathlib import Path

import pytest

from elevsim.cli import main
from tests.helpers import BUILDINGS, GOLDEN

# ALGORITHM.md section 6: R2 goes to B only under marginal_cost (and its no-filter ablation).
HAND_STRATEGIES = [
    "round_robin", "marginal_cost", "no_capacity_filter", "selfish", "nearest_car", "look_eta",
]  # fmt: skip
CASES = [
    ("contract_example", "example_std0.json", "round_robin"),
    ("contract_example", "example_std0.json", "marginal_cost"),
    *[("hand_4x2", "hand_4x2.json", s) for s in HAND_STRATEGIES],
]


@pytest.mark.parametrize(
    ("case", "config", "strategy"), CASES, ids=[f"{c[0]}-{c[2]}" for c in CASES]
)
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
