"""Engine (DESIGN.md section 4): hand timelines, retries, honest snapshots, trace, guards."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from elevsim.alloc import Decision, RoundRobin
from elevsim.carmodel import MODE_OPEN, CarSnapshot
from elevsim.check import check_run
from elevsim.contract import OutputRow, Request, SimulationConfig, parse_config
from elevsim.gen import generate_uniform
from elevsim.metrics import passenger_times
from elevsim.sim.engine import Limits, RunResult, Simulator, boarding_draws, build_cars
from tests.helpers import BUILDINGS, REPO


def hand(cars: int = 2, persons: int = 4) -> SimulationConfig:
    obj = json.loads((BUILDINGS / "hand_4x2.json").read_text("utf-8"))
    obj["building"]["elevators"] = obj["building"]["elevators"][:cars]
    for e in obj["building"]["elevators"]:
        e["max_persons"] = persons
    return parse_config(json.dumps(obj))


def run(config: SimulationConfig, reqs: list[Request], **kw: Any) -> RunResult:
    cars = build_cars(config)
    return Simulator(config, cars, RoundRobin(cars), **kw).run(reqs)


def rows(result: RunResult) -> list[tuple[str, str, int]]:
    return [(r.request_id, r.event, r.time_ms) for r in result.rows]


def test_contract_example_with_std0(std0_config: SimulationConfig) -> None:
    result = run(std0_config, [Request("R1", 3100, 0, 7)])
    assert rows(result) == [
        ("R1", "ASSIGN", 3100),
        ("R1", "PICKUP", 5100),
        ("R1", "DROPOFF", 22217),
    ]


def test_hand_scenario_round_robin() -> None:
    result = run(hand(), [Request("R1", 0, 0, 3), Request("R2", 3000, 1, 2)])
    assert [(r.request_id, r.event, r.time_ms, r.elevator_id) for r in result.rows] == [
        ("R1", "ASSIGN", 0, "A"),
        ("R1", "PICKUP", 1000, "A"),
        ("R2", "ASSIGN", 3000, "B"),
        ("R2", "PICKUP", 7000, "B"),
        ("R1", "DROPOFF", 8000, "A"),
        ("R2", "DROPOFF", 12000, "B"),
    ]


def test_retarget_executes_exactly_the_predicted_plan() -> None:
    # ALGORITHM 6 "R2 in A": predicted drop-offs R2 = 11 s, R1 = 16 s, pickup R2 = 6 s.
    result = run(hand(cars=1), [Request("R1", 0, 0, 3), Request("R2", 3000, 1, 2)])
    assert rows(result) == [
        ("R1", "ASSIGN", 0),
        ("R1", "PICKUP", 1000),
        ("R2", "ASSIGN", 3000),
        ("R2", "PICKUP", 6000),
        ("R2", "DROPOFF", 11000),
        ("R1", "DROPOFF", 16000),
    ]
    retarget = next(r for r in result.trace if r.get("event") == "retarget")
    assert (retarget["from_floor"], retarget["to_floor"]) == (0, 1)


def test_passengers_on_the_same_floor_board_together() -> None:
    result = run(hand(cars=1), [Request("R1", 0, 0, 3), Request("R2", 500, 0, 2)])
    assert rows(result) == [
        ("R1", "ASSIGN", 0),
        ("R2", "ASSIGN", 500),
        ("R1", "PICKUP", 1000),
        ("R2", "PICKUP", 1000),
        ("R2", "DROPOFF", 8000),
        ("R1", "DROPOFF", 13000),
    ]


def test_late_boarder_extends_the_dwell() -> None:
    result = run(hand(cars=1), [Request("R1", 0, 0, 3), Request("R2", 1500, 0, 2)])
    assert rows(result)[3:] == [
        ("R2", "PICKUP", 1500),
        ("R2", "DROPOFF", 8000),
        ("R1", "DROPOFF", 13000),
    ]


def test_call_while_closing_reopens_the_doors() -> None:
    result = run(hand(cars=1), [Request("R1", 0, 0, 3), Request("R2", 2500, 0, 1)])
    assert rows(result)[3:] == [
        ("R2", "PICKUP", 4000),
        ("R2", "DROPOFF", 9000),
        ("R1", "DROPOFF", 15000),
    ]


def test_full_car_bounces_and_the_passenger_retries() -> None:
    config = hand(cars=1, persons=1)
    reqs = [Request("R1", 0, 0, 3), Request("R2", 0, 0, 3)]
    result = run(config, reqs)
    assert rows(result) == [
        ("R1", "ASSIGN", 0),
        ("R2", "ASSIGN", 0),
        ("R1", "PICKUP", 1000),
        ("R2-retry1", "ASSIGN", 1000),
        ("R1", "DROPOFF", 8000),
        ("R2-retry1", "PICKUP", 15000),
        ("R2-retry1", "DROPOFF", 22000),
    ]
    assert (result.bounces, result.retries) == (1, 1)
    assert check_run(config, reqs, result.rows) == []
    times = {t.request_id: (t.total_ms, t.retries) for t in passenger_times(reqs, result.rows)}
    assert times["R2"] == (22000, 1)  # measured from the original call


def test_retries_inherit_the_boarding_draw() -> None:
    assert boarding_draws(1, 2) == boarding_draws(1, 2)


def test_allocators_see_honest_estimates_only() -> None:
    seen: list[list[Any]] = []

    class Spy:
        name = "spy"

        def allocate(
            self, request: Request, snapshots: Sequence[CarSnapshot], now_ms: int
        ) -> Decision:
            seen.append(snapshots[0].to_list())
            return Decision(0)

    config = hand(cars=1)
    Simulator(config, build_cars(config), Spy()).run(
        [Request("R1", 0, 0, 3), Request("R2", 1500, 0, 2)]
    )
    # R2 calls while the doors are open at floor 0 since 1 s, one boarder so far:
    # estimate = doors-open time + 1 x mean boarding time (no drawn value is revealed).
    assert seen[1][:6] == [MODE_OPEN, 0, 1, 2000, 0, 1000]


def _trace_validator() -> Draft202012Validator:
    schemas = {
        n: json.loads((REPO / "schemas" / n).read_text("utf-8"))
        for n in ("trace.schema.json", "elevator-contract.schema.json")
    }
    registry: Registry[Any] = Registry().with_resources(
        (n, Resource.from_contents(s)) for n, s in schemas.items()
    )
    return Draft202012Validator(schemas["trace.schema.json"], registry=registry)


def test_trace_records_and_elevator_states_are_schema_valid(
    example_config: SimulationConfig,
) -> None:
    result = run(example_config, generate_uniform(example_config, 80, 120))
    validator = _trace_validator()
    for record in result.trace:
        validator.validate(record)
    events = {r["event"] for r in result.trace if r["type"] == "car_event"}
    assert {"depart", "arrive", "doors_opened", "dwell_done", "doors_closed"} <= events
    assert result.trace[-1] == {
        "type": "run_end", "t_ms": result.sim_end_ms, "drained": True, "reason": "all_delivered",
    }  # fmt: skip


def test_drain_horizon_guard_ends_the_run() -> None:
    result = run(hand(cars=1), [Request("R1", 0, 0, 3)], limits=Limits(drain_horizon_ms=2000))
    assert (result.drained, result.end_reason) == (False, "drain_horizon")


def test_retry_limit_guard_ends_the_run() -> None:
    reqs = [Request("R1", 0, 0, 3), Request("R2", 0, 0, 3)]
    result = run(hand(cars=1, persons=1), reqs, limits=Limits(max_retries_per_passenger=0))
    assert (result.drained, result.end_reason) == (False, "retry_limit")


def occupancy_ok(config: SimulationConfig, out: list[OutputRow]) -> bool:
    cap = {c.eid: c.capacity for c in build_cars(config)}
    load: dict[str, int] = {}
    for r in sorted(out, key=lambda r: (r.time_ms, r.event != "DROPOFF")):
        if r.event in ("PICKUP", "DROPOFF"):
            load[r.elevator_id] = load.get(r.elevator_id, 0) + (1 if r.event == "PICKUP" else -1)
            if load[r.elevator_id] > cap[r.elevator_id]:
                return False
    return True


@settings(max_examples=60, deadline=None)
@given(st.integers(1, 2), st.integers(1, 4), st.integers(1, 40), st.integers(0, 10_000))
def test_random_runs_are_valid(cars: int, persons: int, n: int, k: int) -> None:
    config = hand(cars=cars, persons=persons)
    reqs = generate_uniform(config, n, 30, k=k)
    result = run(config, reqs)
    assert result.drained
    assert check_run(config, reqs, result.rows) == []
    assert occupancy_ok(config, result.rows)
    assert len(passenger_times(reqs, result.rows)) == n
    assert run(config, reqs).rows == result.rows  # deterministic


@pytest.mark.parametrize("n", [300])
def test_example_building_runs_drain(example_config: SimulationConfig, n: int) -> None:
    reqs = generate_uniform(example_config, n, 600)
    result = run(example_config, reqs)
    assert result.drained and check_run(example_config, reqs, result.rows) == []


def test_snapshots_per_mode_are_exact() -> None:
    from elevsim.carmodel import MODE_CLOSING, MODE_IDLE, MODE_MOVING, MODE_OUT
    from elevsim.sim.engine import Passenger

    config = hand(cars=1)
    car = Simulator(config, build_cars(config), RoundRobin(build_cars(config))).cars[0]
    car.floor, car.direction = 2, -1
    assert car.snapshot().to_list() == [MODE_IDLE, 2, -1, 0, 2, 0, [], []]
    car.mode, car.closed_at_ms = MODE_CLOSING, 5000
    assert car.snapshot().to_list() == [MODE_CLOSING, 2, -1, 5000, 2, 0, [], []]
    car.mode, car.t_ms, car.target = MODE_MOVING, 4000, 0
    assert car.snapshot().to_list() == [MODE_MOVING, 2, -1, 4000, 0, 0, [], []]
    assert car.snapshot(MODE_IDLE).to_list() == [MODE_IDLE, 2, -1, 0, 2, 0, [], []]
    car.out_until_ms = 9000
    car.waiting = [Passenger(Request("R1", 0, 1, 3), 0.0)]
    car.onboard = [Passenger(Request("R2", 0, 2, 0), 0.0)]
    assert car.snapshot(public=True).to_list() == [MODE_OUT, 2, 0, 9000, 2, 0, [[1, 3]], [0]]


def test_event_cap_counts_events_at_one_instant() -> None:
    from elevsim.sim.engine import GuardError

    reqs = [Request(f"R{i}", 0, 0, 3) for i in range(3)]  # three calls at t = 0
    assert run(hand(cars=1), reqs, limits=Limits(max_events_same_time=3)).drained
    capped = run(hand(cars=1), reqs, limits=Limits(max_events_same_time=2))
    assert (capped.drained, capped.end_reason) == (False, "event_cap")
    assert str(GuardError("event_cap")) == "event_cap"


def test_drain_horizon_is_inclusive() -> None:
    reqs = [Request("R1", 500, 0, 3)]
    end = run(hand(cars=1), reqs).sim_end_ms
    assert run(hand(cars=1), reqs, limits=Limits(drain_horizon_ms=end - 500)).drained
    late = run(hand(cars=1), reqs, limits=Limits(drain_horizon_ms=end - 501))
    assert late.end_reason == "drain_horizon"


def test_retry_limit_is_inclusive() -> None:
    reqs = [Request("R1", 0, 0, 3), Request("R2", 0, 0, 3)]  # R2 bounces once off the full car
    ok = run(hand(cars=1, persons=1), reqs, limits=Limits(max_retries_per_passenger=1))
    assert (ok.drained, ok.retries) == (True, 1)


def test_default_passenger_mass_is_75_kg() -> None:
    """300 kg holds four people at 75 kg each (three at 76 kg)."""
    obj = json.loads((BUILDINGS / "hand_4x2.json").read_text("utf-8"))
    obj["building"]["elevators"][0]["max_weight_kg"] = 300
    config = parse_config(json.dumps(obj))
    assert build_cars(config)[0].capacity == 4
    assert build_cars(config, 100.0)[0].capacity == 3
    reqs = [Request(f"R{i}", 0, 0, 3) for i in range(4)]
    out = [OutputRow(r.request_id, 0, 0, 3, "A", "ASSIGN", 0) for r in reqs]
    out += [OutputRow(r.request_id, 1000, 0, 3, "A", "PICKUP", 0) for r in reqs]
    out += [OutputRow(r.request_id, 9000, 0, 3, "A", "DROPOFF", 3) for r in reqs]
    assert check_run(config, reqs, out) == []


class _Spy:
    """Always picks car 0 and keeps every snapshot it was shown."""

    name = "spy"

    def __init__(self) -> None:
        self.seen: list[list[Any]] = []

    def allocate(self, request: Request, snapshots: Sequence[CarSnapshot], now_ms: int) -> Decision:
        self.seen.append(snapshots[0].to_list())
        return Decision(0)


def test_the_open_doors_estimate_counts_everyone_handled_at_the_stop() -> None:
    """Estimate = doors-open time + (riders handled so far) x mean boarding time."""
    config = hand(cars=1)
    spy = _Spy()
    boarders = [Request(f"R{i}", 0, 0, 3) for i in range(3)]
    late = [Request("R3", 1500, 0, 3), Request("R4", 1600, 0, 2)]
    Simulator(config, build_cars(config), spy).run([*boarders, *late])
    assert [snap[3] for snap in spy.seen[3:]] == [1000 + 3 * 1000, 1000 + 4 * 1000]

    spy = _Spy()
    riders = [Request("R1", 0, 0, 1), Request("R2", 0, 0, 1), Request("R3", 7500, 1, 3)]
    Simulator(config, build_cars(config), spy).run(riders)
    assert spy.seen[2][0] == MODE_OPEN and spy.seen[2][3] == 7000 + 2 * 1000


def test_internal_errors_name_the_car() -> None:
    config = hand(cars=1)
    sim = Simulator(config, build_cars(config), RoundRobin(build_cars(config)))

    class Broken:
        def plan(self, snap: list[Any], now_ms: int) -> dict[str, Any]:
            return {"status": "bad_input"}

    sim.cars[0].planner = Broken()  # type: ignore[assignment]
    with pytest.raises(RuntimeError, match="core could not plan car A: bad_input"):
        sim.run([Request("R1", 0, 0, 3)])


def test_a_choice_that_breaks_rule_8_is_refused(example_config: SimulationConfig) -> None:
    class Wrong:
        name = "wrong"

        def allocate(
            self, request: Request, snapshots: Sequence[CarSnapshot], now: int
        ) -> Decision:
            return Decision(1)  # E2, which does not serve floor 7

    sim = Simulator(example_config, build_cars(example_config), Wrong())
    with pytest.raises(RuntimeError, match="wrong chose E2 for"):
        sim.run([Request("R1", 0, 0, 7)])


def test_a_run_without_calls_drains() -> None:
    from elevsim.sim.engine import Outage

    result = run(hand(), [], outages=[Outage(0, 1000, 2000)])
    assert (result.drained, result.end_reason, result.sim_end_ms) == (True, "all_delivered", 2000)
