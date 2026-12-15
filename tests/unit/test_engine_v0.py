"""Walking-skeleton engine: FIFO, one passenger at a time, round robin (ROADMAP C1)."""

from __future__ import annotations

import json
from collections.abc import Sequence

from elevsim.alloc import Decision, RoundRobin
from elevsim.carmodel import MODE_IDLE, MODE_MOVING, CarSnapshot
from elevsim.contract import OutputRow, Request, SimulationConfig, parse_config
from elevsim.gen import generate_uniform
from elevsim.sim.engine import Simulator, boarding_draws, build_cars
from tests.helpers import BUILDINGS


def run(config: SimulationConfig, reqs: list[Request]) -> list[OutputRow]:
    cars = build_cars(config)
    return Simulator(config, cars, RoundRobin(cars)).run(reqs).rows


def times(rows: list[OutputRow]) -> list[tuple[str, str, int]]:
    return [(r.request_id, r.event, r.time_ms) for r in rows]


def test_contract_example_with_std0(std0_config: SimulationConfig) -> None:
    rows = run(std0_config, [Request("R1", 3100, 0, 7)])
    # open 2.0 -> board 1.2 -> close 2.5 -> travel 7 floors 11.417 -> open 2.0
    assert times(rows) == [("R1", "ASSIGN", 3100), ("R1", "PICKUP", 5100), ("R1", "DROPOFF", 22217)]
    assert round(22217 / 1000, 2) == 22.22  # the value printed in the contract


def test_hand_scenario_round_robin(hand_config: SimulationConfig) -> None:
    rows = run(hand_config, [Request("R1", 0, 0, 3), Request("R2", 3000, 1, 2)])
    assert [(r.request_id, r.event, r.time_ms, r.elevator_id) for r in rows] == [
        ("R1", "ASSIGN", 0, "A"),
        ("R1", "PICKUP", 1000, "A"),
        ("R2", "ASSIGN", 3000, "B"),
        ("R2", "PICKUP", 7000, "B"),
        ("R1", "DROPOFF", 8000, "A"),
        ("R2", "DROPOFF", 12000, "B"),
    ]


def one_car_config() -> SimulationConfig:
    obj = json.loads((BUILDINGS / "hand_4x2.json").read_text("utf-8"))
    obj["building"]["elevators"] = obj["building"]["elevators"][:1]
    return parse_config(json.dumps(obj))


def test_fifo_one_passenger_at_a_time() -> None:
    rows = run(one_car_config(), [Request("R1", 0, 0, 3), Request("R2", 500, 0, 2)])
    # R2 calls while A's doors open for R1 but v0 boards one at a time: A returns for R2.
    assert times(rows) == [
        ("R1", "ASSIGN", 0),
        ("R2", "ASSIGN", 500),
        ("R1", "PICKUP", 1000),
        ("R1", "DROPOFF", 8000),
        ("R2", "PICKUP", 15000),
        ("R2", "DROPOFF", 21000),
    ]


def test_snapshots_reach_the_allocator(hand_config: SimulationConfig) -> None:
    seen: list[list[list[object]]] = []

    class Spy:
        name = "spy"

        def allocate(
            self, request: Request, snapshots: Sequence[CarSnapshot], now_ms: int
        ) -> Decision:
            seen.append([s.to_list() for s in snapshots])
            return Decision(0)

    cars = build_cars(hand_config)
    Simulator(hand_config, cars, Spy()).run([Request("R1", 0, 0, 3), Request("R2", 3000, 1, 2)])
    assert seen[0][0] == [MODE_IDLE, 0, 0, 0, 0, 0, [], []]
    # At t=3 s car A has just left floor 0 for floor 3 with R1 onboard.
    assert seen[1][0] == [MODE_MOVING, 0, 1, 3000, 3, 0, [], [3]]


def test_boarding_draws_are_seeded() -> None:
    assert boarding_draws(42, 5) == boarding_draws(42, 5)
    assert boarding_draws(42, 5) != boarding_draws(43, 5)
    assert boarding_draws(42, 3) == boarding_draws(42, 5)[:3]


def test_deterministic_and_complete(example_config: SimulationConfig) -> None:
    reqs = generate_uniform(example_config, 60, 300)
    first, second = run(example_config, reqs), run(example_config, reqs)
    assert first == second
    assert len(first) == 3 * len(reqs)
    cars = build_cars(example_config)
    result = Simulator(example_config, cars, RoundRobin(cars)).run(reqs)
    assert result.drained and result.delivered == len(reqs)
