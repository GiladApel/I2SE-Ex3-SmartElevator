"""NFR-02 regression guard: 10,000 requests, 30 floors, 8 cars. Target < 5 s on a laptop
(marginal_cost: 1.7 s on the development machine); the CI bound is lenient to avoid flakiness."""

from __future__ import annotations

import json
import time

from elevsim.alloc import make_allocator
from elevsim.contract import parse_config
from elevsim.gen import generate_uniform
from elevsim.sim.engine import Simulator, build_cars

CI_BOUND_S = 20.0


def bench_config() -> str:
    car = {
        "floors": {"min": 0, "max": 29}, "initial_floor": 0, "max_weight_kg": 1000,
        "max_persons": 13, "door_open_s": 2.0, "door_close_s": 2.5, "max_speed_floors_per_s": 2.5,
        "acceleration_floors_per_s2": 1.0, "boarding_time_s": {"mean": 1.2, "std": 0.3, "min": 0.3},
    }  # fmt: skip
    elevators = [{"id": f"E{i}", **car} for i in range(8)]
    building = {"name": "bench", "floors": {"min": 0, "max": 29}, "elevators": elevators}
    return json.dumps({"seed": 7, "building": building})


def test_ten_thousand_requests_thirty_floors_eight_cars() -> None:
    config = parse_config(bench_config())
    reqs = generate_uniform(config, 10_000, 4 * 3600)
    cars = build_cars(config)
    started = time.perf_counter()
    result = Simulator(config, cars, make_allocator("marginal_cost", cars)).run(reqs)
    elapsed = time.perf_counter() - started
    print(f"NFR-02: {elapsed:.2f} s for 10,000 requests")
    assert result.drained
    assert elapsed < CI_BOUND_S
