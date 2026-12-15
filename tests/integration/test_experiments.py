"""Paired experiments (ADR-0016): every method runs on the same request file per cell, results
do not depend on the process pool, and `elevsim compare` reports win counts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from elevsim.check import Violation
from elevsim.cli import EXIT_BAD_INPUT, EXIT_CHECK_FAILED, EXIT_OK, main
from elevsim.contract import ContractError, load_config
from elevsim.experiments import paired
from elevsim.experiments.paired import (
    Experiment,
    cells,
    compare,
    load_experiment,
    requests_sha256,
    run_cells,
)
from elevsim.traffic import generate
from tests.helpers import BUILDINGS, REPO

TRAFFIC = REPO / "configs" / "traffic"


def tiny(tmp_path: Path, **kw: Any) -> Path:
    obj: dict[str, Any] = {
        "experiment_version": 1,
        "name": "tiny",
        "building": str(BUILDINGS / "office_21f_6c.json"),
        "profiles": [str(TRAFFIC / "up_peak.json"), str(TRAFFIC / "lunch.json")],
        "loads": [1.0, 1.5],
        "replicates": 2,
        "strategies": ["marginal_cost", "look_eta", "round_robin"],
        "proposed": "marginal_cost",
        "duration_s": 90,
    } | kw
    path = tmp_path / "exp.json"
    path.write_text(json.dumps(obj), encoding="utf-8")
    return path


@pytest.fixture
def exp(tmp_path: Path) -> Experiment:
    return load_experiment(tiny(tmp_path))


@pytest.mark.parametrize("name", ["phase1", "smoke", "outage"])
def test_shipped_experiments_load(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.chdir(REPO)
    e = load_experiment(REPO / "configs" / "experiments" / f"{name}.json")
    assert e.name == name
    assert e.proposed in e.strategies
    assert all(p.duration_s == e.duration_s for p in e.profiles)


@pytest.mark.parametrize(
    ("kw", "message"),
    [
        ({"proposed": "selfish"}, "proposed"),
        ({"profiles": [str(TRAFFIC / "lunch.json"), str(TRAFFIC / "lunch.json")]}, "unique"),
        ({"seeds": 2}, "Additional properties"),
        ({"outages": [{"elevator_id": "Z9", "start_s": 0, "end_s": 1}]}, "unknown elevator"),
    ],
)
def test_bad_experiments_are_rejected(tmp_path: Path, kw: dict[str, Any], message: str) -> None:
    with pytest.raises(ContractError, match=message):
        load_experiment(tiny(tmp_path, **kw))


def test_same_profile_twice_is_rejected(tmp_path: Path) -> None:
    copy = tmp_path / "lunch2.json"
    copy.write_text((TRAFFIC / "lunch.json").read_text("utf-8"), encoding="utf-8")
    with pytest.raises(ContractError, match="lunch"):
        load_experiment(tiny(tmp_path, profiles=[str(TRAFFIC / "lunch.json"), str(copy)]))


def test_cells_cover_profile_load_replicate(exp: Experiment) -> None:
    assert len(cells(exp)) == 2 * 2 * 2
    assert cells(exp)[0] == ("up_peak", 1.0, 0)


def test_every_method_runs_on_the_same_file(exp: Experiment) -> None:
    config = load_config(exp.building)
    runs = run_cells(exp, cells(exp)[:2], jobs=1)
    assert len(runs) == 2 * len(exp.strategies)
    for cell in cells(exp)[:2]:
        mine = [r for r in runs if (r.profile, r.load, r.k) == cell]
        assert [r.strategy for r in mine] == list(exp.strategies)
        profile = next(p for p in exp.profiles if p.profile == cell[0]).scaled(cell[1])
        expected = generate(config, profile, cell[2])
        assert {(r.requests, r.requests_sha256) for r in mine} == {
            (len(expected), requests_sha256(expected))
        }


def test_results_do_not_depend_on_the_pool(exp: Experiment) -> None:
    serial = run_cells(exp, cells(exp), jobs=1)
    assert run_cells(exp, cells(exp)[::-1], jobs=2) == serial
    assert all(r.violations == 0 and r.drained for r in serial)


def test_comparison_counts_and_schema(exp: Experiment) -> None:
    runs = run_cells(exp, cells(exp), jobs=1)
    c = compare(exp, runs)
    schema = json.loads((REPO / "schemas" / "summary.schema.json").read_text("utf-8"))
    Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/Comparison"}).validate(c)
    assert (c["cells"], c["runs"], c["check_violations"]) == (8, 24, 0)
    overall = [v for v in c["versus"] if v["scope"] == "all" and v["metric"] == "total_mean"]
    assert [v["strategy"] for v in overall] == ["look_eta", "round_robin"]
    for v in c["versus"]:
        n = v["won"] + v["lost"] + v["tied"]
        assert n == (8 if v["scope"] == "all" else 4)
    by_cell = {(r.profile, r.load, r.k, r.strategy): r for r in runs}
    won = sum(
        by_cell[(*cell, "marginal_cost")].metrics["total"]["mean"]
        < by_cell[(*cell, "look_eta")].metrics["total"]["mean"]
        for cell in cells(exp)
    )
    assert overall[0]["won"] == won


def test_compare_cli_is_deterministic(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tiny(tmp_path, loads=[1.0], replicates=1)
    for jobs, out in (("1", "a"), ("2", "b")):
        argv = ["compare", "--experiment", str(path), "--jobs", jobs, "--out", str(tmp_path / out)]
        assert main(argv) == EXIT_OK
    assert "marginal_cost vs look_eta" in capsys.readouterr().out
    a, b = tmp_path / "a", tmp_path / "b"
    assert (a / "cells.csv").read_bytes() == (b / "cells.csv").read_bytes()

    def no_env(p: Path) -> dict[str, Any]:
        obj: dict[str, Any] = json.loads((p / "comparison.json").read_text("utf-8"))
        del obj["env"]
        return obj

    assert no_env(a) == no_env(b)


def test_compare_cli_fails_on_a_checker_violation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(paired, "check_run", lambda *a, **kw: [Violation("order", "x")])
    path = tiny(tmp_path, loads=[1.0], replicates=1)
    argv = ["compare", "--experiment", str(path), "--jobs", "1", "--out", str(tmp_path / "o")]
    assert main(argv) == EXIT_CHECK_FAILED
    assert main(["compare", "--experiment", str(tmp_path / "missing.json")]) == EXIT_BAD_INPUT


def test_outages_reach_the_simulator(tmp_path: Path) -> None:
    e = load_experiment(tiny(tmp_path, outages=[{"elevator_id": "E1", "start_s": 0, "end_s": 80}]))
    plain = load_experiment(tiny(tmp_path))
    cell = [cells(e)[0]]
    hit, base = run_cells(e, cell, jobs=1), run_cells(plain, cell, jobs=1)
    assert [r.requests_sha256 for r in hit] == [r.requests_sha256 for r in base]
    assert [r.metrics for r in hit] != [r.metrics for r in base]
