"""Failure scenarios (TESTING.md section 5): overload and cars out of service (ADR-0010)."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from elevsim.alloc import make_allocator
from elevsim.check import check_run
from elevsim.cli import EXIT_OK, main
from elevsim.contract import (
    Request,
    SimulationConfig,
    load_config,
    parse_config,
    write_requests,
)
from elevsim.gen import generate_uniform
from elevsim.metrics import passenger_times, summarize
from elevsim.sim.engine import Outage, RunResult, Simulator, build_cars
from elevsim.traffic import generate, load_profile
from tests.helpers import BUILDINGS, REPO


def hand(cars: int = 2, persons: int = 4) -> SimulationConfig:
    obj = json.loads((BUILDINGS / "hand_4x2.json").read_text("utf-8"))
    obj["building"]["elevators"] = obj["building"]["elevators"][:cars]
    for e in obj["building"]["elevators"]:
        e["max_persons"] = persons
    return parse_config(json.dumps(obj))


def run(
    config: SimulationConfig, reqs: list[Request], strategy: str, outages: list[Outage]
) -> RunResult:
    cars = build_cars(config)
    return Simulator(config, cars, make_allocator(strategy, cars), outages=outages).run(reqs)


def assert_sound(config: SimulationConfig, reqs: list[Request], result: RunResult) -> None:
    assert result.drained, result.end_reason
    assert check_run(config, reqs, result.rows) == []
    assert len(passenger_times(reqs, result.rows)) == len(reqs), "nobody is lost"


@pytest.mark.parametrize("strategy", ["round_robin", "nearest_car", "marginal_cost"])
def test_overload_ends_within_the_guards(strategy: str) -> None:
    config = hand(cars=2, persons=2)
    reqs = generate_uniform(config, 120, 60)  # about 4x what two small cars can carry
    result = run(config, reqs, strategy, [])
    assert_sound(config, reqs, result)
    if strategy == "round_robin":
        assert result.bounces > 0  # capacity-blind baselines meet full cars
    if strategy == "marginal_cost":
        relaxed = [r for r in result.trace if r["type"] == "decision" and r["capacity_relaxed"]]
        assert relaxed, "overload forces the capacity filter to relax"


def test_moving_car_finishes_its_segment_and_evacuates() -> None:
    # A boards R1 (0 -> 3) and R2 (0 -> 1), leaves floor 0 at 4 s for floor 1; the outage
    # starts at 4 s. A finishes the segment: R2 gets off at 1 as planned, R1 is evacuated there.
    config = hand(cars=2)
    reqs = [Request("R1", 0, 0, 3), Request("R2", 500, 0, 1)]
    result = run(config, reqs, "nearest_car", [Outage(0, 4000, 60000)])
    assert_sound(config, reqs, result)
    events = [(r.request_id, r.event, r.elevator_id, r.floor) for r in result.rows]
    assert ("R2", "DROPOFF", "A", 1) in events
    assert ("R1-retry1", "ASSIGN", "B", 1) in events, "R1 calls again from floor 1"
    assert ("R1-retry1", "DROPOFF", "B", 3) in events
    assert result.evacuations == 1
    # At floor 1 (doors open at 7 s) R2 gets off and R1 is let out: 1 s each.
    stop = _car_events(result, "A")[6:9]
    assert stop == [("doors_opened", 7000), ("dwell_done", 9000), ("doors_closed", 10000)]


def _car_events(result: RunResult, car: str) -> list[tuple[str, int]]:
    return [
        (r["event"], r["t_ms"])
        for r in result.trace
        if r["type"] == "car_event" and r["elevator_id"] == car
    ]


def test_closing_car_reopens_to_evacuate() -> None:
    # A's doors close from 2 s to 3 s at floor 0 with R1 on board; the outage starts at 2 s.
    config = hand(cars=2)
    reqs = [Request("R1", 0, 0, 3)]
    result = run(config, reqs, "marginal_cost", [Outage(0, 2000, 60000)])
    assert_sound(config, reqs, result)
    events = [(r.request_id, r.event, r.elevator_id, r.floor) for r in result.rows]
    assert ("R1-retry1", "ASSIGN", "B", 0) in events
    assert ("R1-retry1", "DROPOFF", "B", 3) in events
    retry = next(r for r in result.rows if r.request_id == "R1-retry1")
    assert retry.time_ms == 4000  # reopened at 3 s, doors open at 4 s
    assert result.evacuations == 1


def test_waiting_passengers_call_again_at_the_outage_start() -> None:
    config = hand(cars=2)
    reqs = [Request("R1", 0, 3, 0), Request("R2", 100, 1, 0)]  # both assigned while A is free
    result = run(config, reqs, "round_robin", [Outage(0, 500, 60000)])
    assert_sound(config, reqs, result)
    waiting = [r for r in result.trace if r["type"] == "bounce" and r["reason"] == "outage_waiting"]
    assert waiting and all(b["elevator_id"] == "A" for b in waiting)
    after = [r for r in result.rows if r.event == "ASSIGN" and 500 <= r.time_ms < 60000]
    assert all(r.elevator_id == "B" for r in after)


def test_all_eligible_cars_out_serves_after_the_window() -> None:
    config = hand(cars=1)
    reqs = [Request("R1", 1000, 0, 2)]
    result = run(config, reqs, "marginal_cost", [Outage(0, 0, 5000)])
    assert_sound(config, reqs, result)
    pickup = next(r for r in result.rows if r.event == "PICKUP")
    assert pickup.time_ms == 6000  # back at 5 s, doors open at 6 s


def test_outage_runs_through_the_cli_with_a_run_config(tmp_path: Path) -> None:
    config = BUILDINGS / "example.config.json"
    reqs = tmp_path / "requests.csv"
    from elevsim.contract import load_config

    write_requests(reqs, generate_uniform(load_config(config), 150, 300))
    run_cfg = tmp_path / "run.json"
    run_cfg.write_text(
        json.dumps(
            {
                "run_config_version": 1,
                "name": "outage-test",
                "contract_config": str(config),
                "requests": str(reqs),
                "strategy": "marginal_cost",
                "outages": [{"elevator_id": "E1", "start_s": 60, "end_s": 240}],
                "limits": {"drain_horizon_s": 7200},
                "output_dir": str(tmp_path / "out"),
            }
        ),
        "utf-8",
    )
    assert main(["simulate", "--run", str(run_cfg)]) == EXIT_OK
    summary = json.loads((tmp_path / "out" / "summary.json").read_text("utf-8"))
    assert summary["check"]["passed"] and summary["drained"]
    assert summary["counts"]["retries"] > 0


@pytest.mark.parametrize("name", sorted(p.name for p in (REPO / "configs" / "runs").glob("*.json")))
def test_committed_run_configs_are_valid(name: str) -> None:
    from elevsim.runconfig import load_run_config

    rc = load_run_config(REPO / "configs" / "runs" / name)
    assert (REPO / rc.contract_config).exists() and (REPO / rc.requests).exists()


def test_capacity_filter_does_not_collapse_at_double_down_peak() -> None:
    """Regression (phase1, down_peak x2.0, k = 0): the hard capacity filter sent callers to far
    cars at any price (median +80 s) to avoid one predicted bounce, and lost badly to the
    `no_capacity_filter` ablation (mean 265 s vs 159 s, bounces 1550 vs 667)."""
    config = load_config(BUILDINGS / "office_21f_6c.json")
    profile = load_profile(REPO / "configs" / "traffic" / "down_peak.json")
    reqs = generate(config, replace(profile, duration_s=1800).scaled(2.0), k=0)
    mean, bounces = {}, {}
    for strategy in ("marginal_cost", "no_capacity_filter"):
        result = run(config, reqs, strategy, [])
        assert result.drained
        mean[strategy] = summarize(passenger_times(reqs, result.rows))["total"]["mean"]
        bounces[strategy] = result.bounces
    assert mean["marginal_cost"] <= 1.05 * mean["no_capacity_filter"]
    assert bounces["marginal_cost"] <= 1.25 * bounces["no_capacity_filter"]  # some by design


def test_outage_during_an_open_door_dwell_evacuates_after_the_boarding() -> None:
    """A opens at floor 0 at 1 s; R1 boards until 2 s. A fails at 1.5 s: R1 gets out (1 s more),
    calls again (R1-retry1, to B), and A's doors close at 3 s."""
    result = run(hand(), [Request("R1", 0, 0, 3)], "round_robin", [Outage(0, 1500, 60000)])
    assert [(r.request_id, r.event, r.time_ms, r.elevator_id) for r in result.rows][:3] == [
        ("R1", "ASSIGN", 0, "A"),
        ("R1", "PICKUP", 1000, "A"),
        ("R1-retry1", "ASSIGN", 1500, "B"),
    ]
    a = [
        (r["event"], r["t_ms"])
        for r in result.trace
        if r["type"] == "car_event" and r["elevator_id"] == "A"
    ]
    assert ("dwell_done", 3000) in a and ("doors_closed", 4000) in a
    assert result.evacuations == 1


def test_two_outages_keep_their_own_windows() -> None:
    """A is out 1-9 s, B 2-5 s. A call at 3 s finds both out and goes to B, back first."""
    reqs = [Request("R1", 3000, 0, 1)]
    result = run(hand(), reqs, "marginal_cost", [Outage(0, 1000, 9000), Outage(1, 2000, 5000)])
    assert result.rows[0].elevator_id == "B"
    events = [
        (r["elevator_id"], r["event"], r["t_ms"]) for r in result.trace if r["type"] == "car_event"
    ]
    assert ("A", "in_service", 9000) in events and ("B", "in_service", 5000) in events
    assert result.drained


def test_an_outage_that_ends_during_the_evacuation_returns_the_car_to_service() -> None:
    """A fails at 1.5 s while R1 boards; the outage ends at 2.5 s, before A's doors close (4 s)."""
    result = run(hand(), [Request("R1", 0, 0, 3)], "round_robin", [Outage(0, 1500, 2500)])
    assert result.evacuations == 1
    assert _car_events(result, "A")[-2:] == [("doors_closed", 4000), ("idle", 4000)]
    assert result.drained
