"""NFR-02 regression guard: 10,000 requests, 30 floors, 8 cars. Target < 5 s on a laptop
(marginal_cost: 1.7 s on the development machine); the CI bound is lenient to avoid flakiness."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from elevsim.alloc import make_allocator
from elevsim.contract import parse_config
from elevsim.experiments.paired import cells, load_experiment, run_cells
from elevsim.gen import generate_uniform
from elevsim.sim.engine import Simulator, build_cars
from tests.helpers import BUILDINGS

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


@pytest.mark.slow
def test_thousand_paired_runs_of_five_hundred_requests(tmp_path: Path) -> None:
    """NFR-03: 1,000 paired runs x ~500 requests < 60 s with a process pool (200 cells x 5
    strategies). Opt-in: `pytest -m slow tests/perf`."""
    profile = {
        "profile": "lunch", "duration_s": 1500, "rate_per_min": 20,
        "shares": {"incoming": 0.4, "outgoing": 0.4, "inter_floor": 0.2},
    }  # fmt: skip
    (tmp_path / "p.json").write_text(json.dumps(profile), encoding="utf-8")
    experiment = {
        "experiment_version": 1, "name": "nfr03", "building": str(BUILDINGS / "office_21f_6c.json"),
        "profiles": [str(tmp_path / "p.json")], "loads": [1.0], "replicates": 200,
        "strategies": ["marginal_cost", "look_eta", "nearest_car", "selfish", "round_robin"],
        "proposed": "marginal_cost",
    }  # fmt: skip
    (tmp_path / "e.json").write_text(json.dumps(experiment), encoding="utf-8")
    exp = load_experiment(tmp_path / "e.json")
    started = time.perf_counter()
    runs = run_cells(exp, cells(exp), os.cpu_count() or 1)
    elapsed = time.perf_counter() - started
    mean_requests = sum(r.requests for r in runs) / len(runs)
    print(f"NFR-03: {elapsed:.1f} s for {len(runs)} runs x {mean_requests:.0f} requests")
    assert len(runs) == 1000
    assert all(r.drained and r.violations == 0 for r in runs)
    assert elapsed < 60
