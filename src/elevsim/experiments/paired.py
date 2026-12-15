"""Paired experiments (ADR-0016). A cell is profile x load x replicate k: one request file, and
every strategy runs on it. Cells run in a process pool (each worker loads the core library
itself) and are merged in cell-key order, so results do not depend on the pool."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field, replace
from functools import cache
from itertools import chain, repeat
from pathlib import Path
from typing import Any

from elevsim.alloc import make_allocator
from elevsim.check import check_run
from elevsim.contract import ContractError, Request, SimulationConfig, load_config, requests_csv
from elevsim.experiments.stats import Score, tally
from elevsim.metrics import passenger_times, summarize
from elevsim.provenance import core_hash
from elevsim.runconfig import load_validated, parse_limits, resolve_outages
from elevsim.sim.engine import Limits, Simulator, build_cars
from elevsim.traffic import TrafficProfile, generate, load_profile

ABLATIONS = ("selfish", "no_capacity_filter")
METRICS = ("total_mean", "total_p95")

Cell = tuple[str, float, int]


@dataclass(frozen=True)
class Experiment:
    name: str
    building: Path
    profiles: tuple[TrafficProfile, ...]
    loads: tuple[float, ...]
    replicates: int
    strategies: tuple[str, ...]
    proposed: str
    passenger_kg: float = 75.0
    outages: list[dict[str, Any]] = field(default_factory=list)
    limits: Limits = field(default_factory=Limits)
    duration_s: float | None = None


@dataclass(frozen=True)
class CellRun:
    profile: str
    load: float
    k: int
    strategy: str
    requests: int
    requests_sha256: str
    drained: bool
    end_reason: str
    delivered: int
    stops: int
    retries: int
    bounces: int
    evacuations: int
    violations: int
    metrics: dict[str, dict[str, float]]


def load_experiment(path: Path) -> Experiment:
    obj = load_validated(path, "Experiment", "experiment")
    if obj["proposed"] not in obj["strategies"]:
        raise ContractError([f"experiment: proposed {obj['proposed']!r} is not in strategies"])
    duration = float(obj["duration_s"]) if "duration_s" in obj else None
    profiles = [load_profile(Path(p)) for p in obj["profiles"]]
    if duration is not None:
        profiles = [replace(p, duration_s=duration) for p in profiles]
    names = [p.profile for p in profiles]
    if len(set(names)) < len(names):
        raise ContractError([f"experiment: each profile may appear once, got {names}"])
    building = Path(obj["building"])
    outages: list[dict[str, Any]] = obj.get("outages", [])
    resolve_outages(outages, load_config(building))
    return Experiment(
        name=obj["name"],
        building=building,
        profiles=tuple(profiles),
        loads=tuple(float(x) for x in obj["loads"]),
        replicates=obj["replicates"],
        strategies=tuple(obj["strategies"]),
        proposed=obj["proposed"],
        passenger_kg=float(obj.get("passenger_kg", 75)),
        outages=outages,
        limits=parse_limits(obj.get("limits", {})),
        duration_s=duration,
    )


def cells(exp: Experiment) -> list[Cell]:
    return [
        (p.profile, load, k)
        for p in exp.profiles
        for load in exp.loads
        for k in range(exp.replicates)
    ]


def requests_sha256(reqs: list[Request]) -> str:
    """Equal to sha256 of the requests.csv these requests would be written to."""
    return hashlib.sha256(requests_csv(reqs).encode("utf-8")).hexdigest()


@cache
def _config(path: Path) -> SimulationConfig:
    return load_config(path)


def run_cell(exp: Experiment, cell: Cell) -> list[CellRun]:
    name, load, k = cell
    config = _config(exp.building)
    profile = next(p for p in exp.profiles if p.profile == name)
    reqs = generate(config, profile.scaled(load), k)
    digest = requests_sha256(reqs)
    outages = resolve_outages(exp.outages, config)
    runs = []
    for strategy in exp.strategies:
        cars = build_cars(config, exp.passenger_kg)
        allocator = make_allocator(strategy, cars)
        sim = Simulator(config, cars, allocator, exp.passenger_kg, exp.limits, outages)
        result = sim.run(reqs)
        violations = check_run(
            config,
            reqs,
            result.rows,
            allow_incomplete=not result.drained,
            passenger_kg=exp.passenger_kg,
        )
        runs.append(
            CellRun(
                name,
                load,
                k,
                strategy,
                len(reqs),
                digest,
                result.drained,
                result.end_reason,
                result.delivered,
                result.stops,
                result.retries,
                result.bounces,
                result.evacuations,
                len(violations),
                summarize(passenger_times(reqs, result.rows)),
            )
        )
    return runs


def run_cells(exp: Experiment, todo: Sequence[Cell], jobs: int) -> list[CellRun]:
    order = sorted(todo, key=lambda c: -c[1])  # overloaded cells are slowest: start them first
    if jobs <= 1:
        batches = [run_cell(exp, c) for c in order]
    else:
        with ProcessPoolExecutor(max_workers=min(jobs, len(order))) as pool:
            batches = list(pool.map(run_cell, repeat(exp), order))
    profiles = [p.profile for p in exp.profiles]
    return sorted(
        chain.from_iterable(batches),
        key=lambda r: (profiles.index(r.profile), r.load, r.k, exp.strategies.index(r.strategy)),
    )


def _score(run: CellRun, metric: str) -> Score:
    return Score(run.drained, run.metrics["total"][metric.removeprefix("total_")])


def _avg(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


def compare(exp: Experiment, runs: list[CellRun]) -> dict[str, Any]:
    """Win counts of the proposed strategy against each other one, overall and per profile and
    load. Averages use only the cells where every strategy drained."""
    by = {(r.profile, r.load, r.k, r.strategy): r for r in runs}
    every = cells(exp)
    paired = [c for c in every if all(by[(*c, s)].drained for s in exp.strategies)]
    scopes: list[tuple[str, list[Cell]]] = [("all", every)]
    if len(exp.profiles) > 1:
        scopes += [
            (f"profile:{p.profile}", [c for c in every if c[0] == p.profile]) for p in exp.profiles
        ]
    if len(exp.loads) > 1:
        scopes += [(f"load:{x}", [c for c in every if c[1] == x]) for x in exp.loads]
    versus = []
    for s in exp.strategies:
        if s == exp.proposed:
            continue
        for metric in METRICS:
            for scope, cs in scopes:
                t = tally(
                    (_score(by[(*c, exp.proposed)], metric), _score(by[(*c, s)], metric))
                    for c in cs
                )
                versus.append(
                    {
                        "strategy": s,
                        "ablation": s in ABLATIONS,
                        "metric": metric,
                        "scope": scope,
                        "won": t.won,
                        "lost": t.lost,
                        "tied": t.tied,
                        "p_value": t.p_value,
                    }
                )
    return {
        "comparison_version": 1,
        "experiment": exp.name,
        "inputs": {
            "building": exp.building.as_posix(),
            "building_sha256": _config(exp.building).sha256,
            "core_hash": core_hash(),
        },
        "proposed": exp.proposed,
        "cells": len(every),
        "runs": len(runs),
        "check_violations": sum(r.violations for r in runs),
        "strategies": [
            {
                "strategy": s,
                "ablation": s in ABLATIONS,
                "drained_cells": sum(by[(*c, s)].drained for c in every),
                "paired_cells": len(paired),
                "total_mean_s": _avg([by[(*c, s)].metrics["total"]["mean"] for c in paired]),
                "total_p95_s": _avg([by[(*c, s)].metrics["total"]["p95"] for c in paired]),
            }
            for s in exp.strategies
        ],
        "versus": versus,
    }


CELLS_HEADER = (
    "profile,load,k,strategy,requests,requests_sha256,drained,end_reason,delivered,stops,"
    "retries,bounces,evacuations,violations,"
    + ",".join(f"{m}_{s}" for m in ("total", "wait", "ride") for s in ("mean", "p95", "max"))
)


def write_results(out_dir: Path, runs: list[CellRun], comparison: dict[str, Any]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = [CELLS_HEADER]
    for r in runs:
        stats = [
            f"{r.metrics[m][s]:.3f}"
            for m in ("total", "wait", "ride")
            for s in ("mean", "p95", "max")
        ]
        fields = [
            r.profile,
            str(r.load),
            str(r.k),
            r.strategy,
            str(r.requests),
            r.requests_sha256,
            str(r.drained).lower(),
            r.end_reason,
            str(r.delivered),
            str(r.stops),
            str(r.retries),
            str(r.bounces),
            str(r.evacuations),
            str(r.violations),
            *stats,
        ]
        lines.append(",".join(fields))
    (out_dir / "cells.csv").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    (out_dir / "comparison.json").write_text(
        json.dumps(comparison, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def format_report(c: dict[str, Any]) -> str:
    check = "PASS" if c["check_violations"] == 0 else f"FAIL ({c['check_violations']} violations)"
    n_strat = len(c["strategies"])
    paired = c["strategies"][0]["paired_cells"]
    out = [
        f"{c['experiment']}: {c['cells']} cells x {n_strat} strategies = {c['runs']} runs; "
        f"checker {check}",
        f"{'strategy':<32}{'drained':>9}{'mean s':>10}{'p95 s':>10}"
        f"   (mean over the {paired} cells where every strategy drained)",
    ]
    for s in c["strategies"]:
        name = s["strategy"] + (" (ablation)" if s["ablation"] else "")
        mean = "-" if s["total_mean_s"] is None else f"{s['total_mean_s']:.3f}"
        p95 = "-" if s["total_p95_s"] is None else f"{s['total_p95_s']:.3f}"
        out.append(f"{name:<32}{s['drained_cells']:>5}/{c['cells']:<3}{mean:>10}{p95:>10}")
    for v in c["versus"]:
        if v["scope"] == "all":
            out.append(f"{c['proposed']} vs {v['strategy']}, {v['metric']}:")
        n = v["won"] + v["lost"] + v["tied"]
        out.append(
            f"  {v['scope']:<22} won {v['won']:>3} of {n:<3} lost {v['lost']:>3}  "
            f"tied {v['tied']:>3}  p = {v['p_value']:.2g}"
        )
    return "\n".join(out)
