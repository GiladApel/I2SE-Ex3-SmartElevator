"""Capacity search (ADR-0017): the population signal, the majority rule and the bisection."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from elevsim.capacity import (
    Probe,
    growth,
    load_capacity,
    population,
    search,
    sustainable,
)
from elevsim.cli import EXIT_OK, main
from elevsim.contract import ContractError, OutputRow, Request
from tests.helpers import REPO


def test_population_counts_each_person_until_the_final_dropoff() -> None:
    reqs = [Request("R1", 0, 0, 3), Request("R2", 5000, 0, 3)]
    rows = [
        OutputRow("R1", 0, 0, 3, "A", "ASSIGN", 0),
        OutputRow("R1", 1000, 0, 3, "A", "PICKUP", 0),
        OutputRow("R1-retry1", 4000, 0, 3, "B", "ASSIGN", 0),  # evacuated: still in the system
        OutputRow("R2", 5000, 0, 3, "A", "ASSIGN", 0),
        OutputRow("R1-retry1", 9000, 0, 3, "B", "PICKUP", 0),
        OutputRow("R1-retry1", 16000, 0, 3, "B", "DROPOFF", 3),
    ]
    # R2 is never delivered: it stays in the system to the end.
    assert population(reqs, rows, [0, 4000, 5000, 15999, 16000, 30000]) == [1, 1, 2, 2, 1, 1]


def test_growth_is_the_population_slope_as_a_share_of_arrivals() -> None:
    # One arrival per second for 100 s, nobody served: the population grows by 1 per second.
    reqs = [Request(f"R{i}", 1000 * i, 0, 3) for i in range(1, 101)]
    assert growth(reqs, [], duration_ms=100_000, rate_per_s=1.0) == pytest.approx(1.0)
    # Everybody served at once: no growth.
    rows = [OutputRow(r.request_id, r.time_ms, 0, 3, "A", e, f) for r in reqs for e, f in
            (("ASSIGN", 0), ("PICKUP", 0), ("DROPOFF", 3))]  # fmt: skip
    assert growth(reqs, rows, duration_ms=100_000, rate_per_s=1.0) == pytest.approx(0.0)


def test_a_load_is_sustainable_when_most_seeds_stay_under_the_threshold() -> None:
    assert sustainable([0.01, 0.04, 0.2], 0.05)
    assert not sustainable([0.01, 0.06, 0.2], 0.05)
    assert not sustainable([0.01, None, None], 0.05)  # a run that ended on a guard diverged
    assert sustainable([0.05], 0.05)


def _fake(limit: float) -> tuple[list[float], object]:
    seen: list[float] = []

    def probe(load: float) -> Probe:
        seen.append(load)
        ok = load <= limit
        return Probe(load, 10 * load, (0.0 if ok else 0.5,), ("drain_horizon",), ok, None)

    return seen, probe


@pytest.mark.parametrize("limit", [1.37, 0.41, 4.9])
def test_bisection_brackets_then_narrows_to_the_tolerance(limit: float) -> None:
    seen, probe = _fake(limit)
    lo, hi, probes = search(probe, tolerance=0.02)  # type: ignore[arg-type]
    assert lo <= limit < hi
    assert hi - lo <= 0.02 * (hi + lo)
    assert [p.load for p in probes] == sorted(set(seen))
    assert seen[0] == 1.0


def test_bisection_gives_up_without_a_bracket() -> None:
    _, probe = _fake(1e9)
    with pytest.raises(ValueError, match="no unsustainable load"):
        search(probe, tolerance=0.02)  # type: ignore[arg-type]


def test_capacity_specs_are_schema_checked(tmp_path: Path) -> None:
    spec = json.loads((REPO / "configs/capacity/office.json").read_text("utf-8"))
    assert load_capacity(REPO / "configs/capacity/office.json").name == spec["name"]
    (tmp_path / "x.json").write_text(json.dumps(spec | {"extra": 1}), "utf-8")
    with pytest.raises(ContractError):
        load_capacity(tmp_path / "x.json")


def test_cli_capacity_is_deterministic(tmp_path: Path) -> None:
    spec = {
        "capacity_version": 1,
        "name": "tiny",
        "building": "configs/buildings/office_21f_6c.json",
        "profiles": ["configs/traffic/lunch.json"],
        "strategies": ["nearest_car"],
        "seeds": 1,
        "threshold": 0.05,
        "tolerance": 0.2,
        "duration_s": 300,
    }
    path = tmp_path / "tiny.json"
    path.write_text(json.dumps(spec), "utf-8")
    texts = []
    for run in ("a", "b"):
        assert (
            main(["capacity", "--spec", str(path), "--jobs", "1", "--out", str(tmp_path / run)])
            == EXIT_OK
        )
        data = json.loads((tmp_path / run / "capacity.json").read_text("utf-8"))
        data.pop("env")
        texts.append(json.dumps(data))
        (r,) = data["results"]
        assert (r["profile"], r["strategy"]) == ("lunch", "nearest_car")
        assert r["lo_load"] < r["hi_load"] and r["calls_per_min"] > 0
    assert texts[0] == texts[1]
