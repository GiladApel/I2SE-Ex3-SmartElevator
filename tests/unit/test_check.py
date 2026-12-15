"""The invariant checker rejects hand-broken outputs (TESTING.md section 2)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest

from elevsim.check import check_run
from elevsim.contract import OutputRow, Request, SimulationConfig

REQS = [Request("R1", 0, 0, 3), Request("R2", 3000, 1, 2)]


def good_rows() -> list[OutputRow]:
    return [
        OutputRow("R1", 0, 0, 3, "A", "ASSIGN", 0),
        OutputRow("R1", 1000, 0, 3, "A", "PICKUP", 0),
        OutputRow("R2", 3000, 1, 2, "B", "ASSIGN", 1),
        OutputRow("R2", 7000, 1, 2, "B", "PICKUP", 1),
        OutputRow("R1", 8000, 0, 3, "A", "DROPOFF", 3),
        OutputRow("R2", 12000, 1, 2, "B", "DROPOFF", 2),
    ]


def test_valid_output_passes(hand_config: SimulationConfig) -> None:
    assert check_run(hand_config, REQS, good_rows()) == []


Breaker = Callable[[list[OutputRow]], list[OutputRow]]


def _set(i: int, **kw: object) -> Breaker:
    def f(rows: list[OutputRow]) -> list[OutputRow]:
        rows[i] = replace(rows[i], **kw)  # type: ignore[arg-type]
        return rows

    return f


CASES: list[tuple[str, Breaker]] = [
    (
        "triple",
        lambda rows: [r for r in rows if not (r.request_id == "R1" and r.event == "PICKUP")],
    ),
    ("assign-time", _set(2, time_ms=2500)),
    ("event-order", _set(3, time_ms=2000)),
    ("floors", _set(3, floor=0)),
    ("same-car", _set(3, elevator_id="A")),
    (
        "elevator",
        lambda rows: [replace(r, elevator_id="Z") if r.request_id == "R2" else r for r in rows],
    ),
    ("columns", _set(1, dst=2)),
    ("order", lambda rows: [rows[1], rows[0], *rows[2:]]),
    ("unknown", lambda rows: [*rows, OutputRow("R9", 12000, 0, 1, "A", "ASSIGN", 0)]),
]


@pytest.mark.parametrize(("rule", "breaker"), CASES, ids=[c[0] for c in CASES])
def test_broken_output_is_rejected(
    hand_config: SimulationConfig, rule: str, breaker: Breaker
) -> None:
    violations = check_run(hand_config, REQS, breaker(good_rows()))
    assert any(v.rule == rule for v in violations), [str(v) for v in violations]


def test_rule8_car_must_serve_both(example_config: SimulationConfig) -> None:
    reqs = [Request("R1", 0, 0, 7)]
    rows = [
        OutputRow("R1", 0, 0, 7, "E2", "ASSIGN", 0),
        OutputRow("R1", 2000, 0, 7, "E2", "PICKUP", 0),
        OutputRow("R1", 20000, 0, 7, "E2", "DROPOFF", 7),
    ]
    assert [v.rule for v in check_run(example_config, reqs, rows)] == ["rule 8"]
