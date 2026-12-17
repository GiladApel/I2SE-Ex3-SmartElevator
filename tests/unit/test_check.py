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


# (case, breaker, every violation the checker must report, rule and message)
CASES: list[tuple[str, Breaker, list[str]]] = [
    (
        "triple",
        lambda rows: [r for r in rows if not (r.request_id == "R1" and r.event == "PICKUP")],
        ["[triple] R1: events ['ASSIGN', 'DROPOFF'], expected ASSIGN,PICKUP,DROPOFF"],
    ),
    ("assign-time", _set(2, time_ms=2500), ["[assign-time] R2: ASSIGN at 2.500, request at 3.000"]),
    (
        "event-order",
        _set(3, time_ms=2000),
        [
            "[order] line 5: time 2.000 goes back",
            "[event-order] R2: ASSIGN <= PICKUP <= DROPOFF violated",
            "[physics] B reached 1 too early",
        ],
    ),
    ("floors", _set(3, floor=0), ["[floors] R2: floors [1, 0, 2], expected [1, 1, 2]"]),
    (
        "same-car",
        _set(3, elevator_id="A"),
        [
            "[same-car] R2: rows name different elevators",
            "[physics] A went 1 -> 3 in 1.000 s, needs 5.000 s",
        ],
    ),
    (
        "elevator",
        lambda rows: [replace(r, elevator_id="Z") if r.request_id == "R2" else r for r in rows],
        ["[elevator] R2: unknown elevator 'Z'"],
    ),
    ("columns", _set(1, dst=2), ["[columns] R1: src/dst differ from the request"]),
    (
        "order",
        lambda rows: [rows[1], rows[0], *rows[2:]],
        [
            "[order] line 3: time 0.000 goes back",
            "[triple] R1: events ['PICKUP', 'ASSIGN', 'DROPOFF'], expected ASSIGN,PICKUP,DROPOFF",
        ],
    ),
    (
        "unknown",
        lambda rows: [*rows, OutputRow("R9", 12000, 0, 1, "A", "ASSIGN", 0)],
        ["[unknown] line 8: unknown request_id 'R9'"],
    ),
]


@pytest.mark.parametrize(("case", "breaker", "expected"), CASES, ids=[c[0] for c in CASES])
def test_broken_output_is_rejected(
    hand_config: SimulationConfig, case: str, breaker: Breaker, expected: list[str]
) -> None:
    assert [str(v) for v in check_run(hand_config, REQS, breaker(good_rows()))] == expected


def test_rule8_car_must_serve_both(example_config: SimulationConfig) -> None:
    reqs = [Request("R1", 0, 0, 7)]
    rows = [
        OutputRow("R1", 0, 0, 7, "E2", "ASSIGN", 0),
        OutputRow("R1", 2000, 0, 7, "E2", "PICKUP", 0),
        OutputRow("R1", 20000, 0, 7, "E2", "DROPOFF", 7),
    ]
    assert "[rule 8] R1: E2 does not serve both 0 and 7" in [
        str(v) for v in check_run(example_config, reqs, rows)
    ]


def test_capacity_violation_is_caught() -> None:
    import json

    from elevsim.contract import parse_config
    from tests.helpers import BUILDINGS

    obj = json.loads((BUILDINGS / "hand_4x2.json").read_text("utf-8"))
    obj["building"]["elevators"][0]["max_persons"] = 1
    config = parse_config(json.dumps(obj))
    reqs = [Request("R1", 0, 0, 3), Request("R2", 0, 0, 3)]
    rows = [
        OutputRow("R1", 0, 0, 3, "A", "ASSIGN", 0),
        OutputRow("R2", 0, 0, 3, "A", "ASSIGN", 0),
        OutputRow("R1", 1000, 0, 3, "A", "PICKUP", 0),
        OutputRow("R2", 1000, 0, 3, "A", "PICKUP", 0),
        OutputRow("R1", 9000, 0, 3, "A", "DROPOFF", 3),
        OutputRow("R2", 9000, 0, 3, "A", "DROPOFF", 3),
    ]
    assert [v.rule for v in check_run(config, reqs, rows)] == ["capacity"]


def test_impossible_travel_is_caught(hand_config: SimulationConfig) -> None:
    rows = good_rows()
    rows[4] = replace(rows[4], time_ms=5000)  # A from floor 0 at 1 s to floor 3 at 5 s: < 1+4+1 s
    assert "physics" in [v.rule for v in check_run(hand_config, REQS, rows)]


def test_evacuation_chain_is_accepted(hand_config: SimulationConfig) -> None:
    reqs = [Request("R1", 0, 0, 3)]
    rows = [
        OutputRow("R1", 0, 0, 3, "A", "ASSIGN", 0),
        OutputRow("R1", 1000, 0, 3, "A", "PICKUP", 0),
        OutputRow("R1-retry1", 4000, 0, 3, "B", "ASSIGN", 0),
        OutputRow("R1-retry1", 9000, 0, 3, "B", "PICKUP", 0),
        OutputRow("R1-retry1", 16000, 0, 3, "B", "DROPOFF", 3),
    ]
    assert check_run(hand_config, reqs, rows) == []
    broken = [*rows[:2], replace(rows[2], request_id="R1-retry2"), *rows[3:]]
    assert check_run(hand_config, reqs, broken)  # a gap in the chain


def test_guarded_run_may_stop_before_later_calls(hand_config: SimulationConfig) -> None:
    """A guard that ends the run at 7 s leaves R1 unfinished and R3 (10 s) never called."""
    reqs = [*REQS, Request("R3", 10000, 0, 1)]
    rows = good_rows()[:4]
    assert check_run(hand_config, reqs, rows, allow_incomplete=True) == []
    assert [v.rule for v in check_run(hand_config, reqs, rows)] == ["triple"] * 3


def test_guarded_run_may_not_skip_an_earlier_call(hand_config: SimulationConfig) -> None:
    rows = [r for r in good_rows() if r.request_id != "R1"]
    assert [v.rule for v in check_run(hand_config, REQS, rows, allow_incomplete=True)] == ["triple"]


def _one_person_a() -> SimulationConfig:
    import json

    from elevsim.contract import parse_config
    from tests.helpers import BUILDINGS

    obj = json.loads((BUILDINGS / "hand_4x2.json").read_text("utf-8"))
    obj["building"]["elevators"][0]["max_persons"] = 1
    return parse_config(json.dumps(obj))


def _evacuated_twice(r2_ms: int) -> tuple[list[Request], list[OutputRow]]:
    """R1 is evacuated from A twice (R1-retry1, R1-retry2); A, a one-person car, then takes R2."""
    reqs = [Request("R1", 0, 0, 3), Request("R2", r2_ms, 0, 3)]
    rows = [
        OutputRow("R1", 0, 0, 3, "A", "ASSIGN", 0),
        OutputRow("R1", 1000, 0, 3, "A", "PICKUP", 0),
        OutputRow("R1-retry1", 4000, 0, 3, "A", "ASSIGN", 0),
        OutputRow("R1-retry1", 5000, 0, 3, "A", "PICKUP", 0),
        OutputRow("R1-retry2", 8000, 0, 3, "B", "ASSIGN", 0),
        OutputRow("R2", r2_ms, 0, 3, "A", "ASSIGN", 0),
        OutputRow("R2", r2_ms + 1000, 0, 3, "A", "PICKUP", 0),
        OutputRow("R1-retry2", 12000, 0, 3, "B", "PICKUP", 0),
        OutputRow("R2", 17000, 0, 3, "A", "DROPOFF", 3),
        OutputRow("R1-retry2", 19000, 0, 3, "B", "DROPOFF", 3),
    ]
    return reqs, sorted(rows, key=lambda r: r.time_ms)


def test_an_evacuated_rider_leaves_at_the_retry_assign_even_twice() -> None:
    assert check_run(_one_person_a(), *_evacuated_twice(9000)) == []
    # R2 boards at 7 s, before R1-retry1 is evacuated (its retry is assigned at 8 s).
    assert [str(v) for v in check_run(_one_person_a(), *_evacuated_twice(6000))] == [
        "[capacity] A carries 2 > 1 at 7.000"
    ]


def test_capacity_counts_a_dropoff_as_one_rider() -> None:
    reqs = [Request("R1", 0, 0, 3), Request("R2", 9000, 3, 0), Request("R3", 9000, 3, 0)]
    rows = [
        OutputRow("R1", 0, 0, 3, "A", "ASSIGN", 0),
        OutputRow("R1", 1000, 0, 3, "A", "PICKUP", 0),
        OutputRow("R1", 8000, 0, 3, "A", "DROPOFF", 3),
        OutputRow("R2", 9000, 3, 0, "A", "ASSIGN", 3),
        OutputRow("R3", 9000, 3, 0, "A", "ASSIGN", 3),
        OutputRow("R2", 10000, 3, 0, "A", "PICKUP", 3),
        OutputRow("R3", 10000, 3, 0, "A", "PICKUP", 3),
        OutputRow("R2", 17000, 3, 0, "A", "DROPOFF", 0),
        OutputRow("R3", 17000, 3, 0, "A", "DROPOFF", 0),
    ]
    assert [str(v) for v in check_run(_one_person_a(), reqs, rows)] == [
        "[capacity] A carries 2 > 1 at 10.000"
    ]


def test_capacity_uses_the_passenger_mass(hand_config: SimulationConfig) -> None:
    reqs = [Request("R1", 0, 0, 3), Request("R2", 0, 0, 3)]
    rows = [
        OutputRow("R1", 0, 0, 3, "A", "ASSIGN", 0),
        OutputRow("R2", 0, 0, 3, "A", "ASSIGN", 0),
        OutputRow("R1", 1000, 0, 3, "A", "PICKUP", 0),
        OutputRow("R2", 1000, 0, 3, "A", "PICKUP", 0),
        OutputRow("R1", 9000, 0, 3, "A", "DROPOFF", 3),
        OutputRow("R2", 9000, 0, 3, "A", "DROPOFF", 3),
    ]
    assert check_run(hand_config, reqs, rows) == []
    assert [str(v) for v in check_run(hand_config, reqs, rows, passenger_kg=300.0)] == [
        "[capacity] A carries 2 > 1 at 1.000"
    ]


def test_travel_bounds_are_exact(hand_config: SimulationConfig) -> None:
    """A: 0 -> 3 needs close 1 s + travel 4 s + open 1 s. B starts at 3: floor 1 needs 3 s + 1 s."""
    reqs = [Request("R1", 0, 0, 3), Request("R2", 0, 1, 2)]

    def rows(a_drop: int, b_pick: int) -> list[OutputRow]:
        out = [
            OutputRow("R1", 0, 0, 3, "A", "ASSIGN", 0),
            OutputRow("R2", 0, 1, 2, "B", "ASSIGN", 1),
            OutputRow("R1", 1000, 0, 3, "A", "PICKUP", 0),
            OutputRow("R2", b_pick, 1, 2, "B", "PICKUP", 1),
            OutputRow("R1", 1000 + a_drop, 0, 3, "A", "DROPOFF", 3),
            OutputRow("R2", 20000, 1, 2, "B", "DROPOFF", 2),
        ]
        return sorted(out, key=lambda r: r.time_ms)

    assert check_run(hand_config, reqs, rows(6000, 4000)) == []
    assert [str(v) for v in check_run(hand_config, reqs, rows(5999, 4000))] == [
        "[physics] A went 0 -> 3 in 5.999 s, needs 6.000 s"
    ]
    assert [str(v) for v in check_run(hand_config, reqs, rows(6000, 3999))] == [
        "[physics] B reached 1 too early"
    ]


def test_a_floor_the_car_cannot_reach_is_reported_not_crashed_on(
    hand_config: SimulationConfig,
) -> None:
    for first in (False, True):
        rows = good_rows()
        if first:
            rows = [
                replace(r, floor=4) if r.event == "PICKUP" and r.request_id == "R1" else r
                for r in rows
            ]
        else:
            rows = [
                replace(r, floor=4) if r.event == "DROPOFF" and r.request_id == "R1" else r
                for r in rows
            ]
        assert [v.rule for v in check_run(hand_config, REQS, rows)] == ["floors"]
    # The check goes on past the unknown floor: A then reaches 3 too early.
    rows = [
        replace(r, floor=4) if r.event == "PICKUP" and r.request_id == "R1" else r
        for r in good_rows()
    ]
    rows[4] = replace(rows[4], time_ms=4000)
    rows.sort(key=lambda r: r.time_ms)
    assert [v.rule for v in check_run(hand_config, REQS, rows)] == ["floors", "physics"]


def test_guarded_run_edges(hand_config: SimulationConfig) -> None:
    rows = good_rows()[:4]  # stops at 7 s
    at_stop = [*REQS, Request("R3", 7000, 0, 1)]
    assert check_run(hand_config, at_stop, rows, allow_incomplete=True) == []
    between = [*REQS, Request("R3", 5000, 0, 1)]  # after the second-last row, before the last
    assert [str(v) for v in check_run(hand_config, between, rows, allow_incomplete=True)] == [
        "[triple] R3: events [], expected ASSIGN,PICKUP,DROPOFF"
    ]
    assert check_run(hand_config, [Request("R1", 0, 0, 3)], [], allow_incomplete=True) == []
    skipped_then_checked = [*REQS, Request("R3", 7000, 0, 1), Request("R4", 7000, 0, 1)]
    with_r4 = [*rows, OutputRow("R4", 7000, 0, 1, "Z", "ASSIGN", 0)]
    assert [
        str(v) for v in check_run(hand_config, skipped_then_checked, with_r4, allow_incomplete=True)
    ] == ["[elevator] R4: unknown elevator 'Z'"]


def test_broken_retry_chains(hand_config: SimulationConfig) -> None:
    reqs = [Request("R1", 0, 0, 3)]
    complete = [
        OutputRow("R1", 0, 0, 3, "A", "ASSIGN", 0),
        OutputRow("R1", 1000, 0, 3, "A", "PICKUP", 0),
        OutputRow("R1", 8000, 0, 3, "A", "DROPOFF", 3),
    ]
    retry = [
        OutputRow("R1-retry1", 9000, 3, 3, "Z", "ASSIGN", 3),
        OutputRow("R1-retry1", 9000, 3, 3, "Z", "PICKUP", 3),
        OutputRow("R1-retry1", 9000, 3, 3, "Z", "DROPOFF", 3),
    ]
    assert [str(v) for v in check_run(hand_config, reqs, complete + retry)] == [
        "[chain] R1: superseded by a retry but has ['ASSIGN', 'PICKUP', 'DROPOFF']",
        "[elevator] R1-retry1: unknown elevator 'Z'",
    ]
    before = [
        OutputRow("R1", 2000, 0, 3, "A", "ASSIGN", 0),
        OutputRow("R1-retry1", 1000, 0, 3, "B", "ASSIGN", 0),
    ]
    reqs2 = [Request("R1", 2000, 0, 3)]
    assert "[chain] R1-retry1: retry assigned before the request it replaces" in [
        str(v) for v in check_run(hand_config, reqs2, before, allow_incomplete=True)
    ]
    same_time = [
        OutputRow("R1", 0, 0, 3, "A", "ASSIGN", 0),
        OutputRow("R1-retry1", 0, 0, 3, "B", "ASSIGN", 0),
        OutputRow("R1-retry1", 5000, 0, 3, "B", "PICKUP", 0),
        OutputRow("R1-retry1", 11000, 0, 3, "B", "DROPOFF", 3),
    ]
    assert check_run(hand_config, reqs, same_time) == []


def test_the_first_leg_starts_at_the_requested_floor(hand_config: SimulationConfig) -> None:
    rows = [
        replace(r, src=1, floor=1) if r.request_id == "R1" and r.event != "DROPOFF" else r
        for r in good_rows()
    ]
    rows = [replace(r, src=1) if r.request_id == "R1" else r for r in rows]
    assert [v.rule for v in check_run(hand_config, REQS, rows)] == ["columns", "floors", "physics"]
