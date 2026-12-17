"""Capacity search (ADR-0017): the highest arrival rate a building sustains, per traffic profile
and method.

A load is sustainable when, for a majority of seeds, the number of people in the system does not
grow over the second half of the arrival window: its least-squares slope, as a share of the arrival
rate, stays at or under a threshold. The search brackets the limit from the profile's own rate in
steps of x1.5 and then bisects until the bracket is within the tolerance of its midpoint.
"""

from __future__ import annotations

import bisect
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from functools import cache
from itertools import repeat
from pathlib import Path
from typing import Any

from elevsim.alloc import make_allocator
from elevsim.contract import ContractError, OutputRow, Request, SimulationConfig, load_config
from elevsim.metrics import passenger_times, summarize
from elevsim.provenance import core_hash
from elevsim.runconfig import load_validated
from elevsim.sim.engine import Limits, Simulator, build_cars
from elevsim.traffic import TrafficProfile, arrivals_per_s, generate, load_profile

GRID_MS = 10_000  # population sample step
STEP = 1.5  # bracketing factor: overshoots the limit by at most this much (overload runs are slow)
BOUND = 32.0  # the bracket stays within [1/32, 32] x the profile's rate
MEASURED = (
    "all_delivered",
    "drain_horizon",
)  # the run reached the window's end; other guards: diverged


@dataclass(frozen=True)
class CapacitySpec:
    name: str
    building: Path
    profiles: tuple[TrafficProfile, ...]
    strategies: tuple[str, ...]
    seeds: int
    threshold: float
    tolerance: float
    passenger_kg: float = 75.0


@dataclass(frozen=True)
class Probe:
    load: float
    calls_per_min: float
    growth: tuple[float | None, ...]  # per seed; None when a guard ended the run
    ended: tuple[str, ...]
    sustainable: bool
    total_mean_s: float | None  # delivered passengers, averaged over seeds


def load_capacity(path: Path) -> CapacitySpec:
    obj = load_validated(path, "Capacity", "capacity spec")
    profiles = [load_profile(Path(p)) for p in obj["profiles"]]
    if "duration_s" in obj:
        profiles = [replace(p, duration_s=float(obj["duration_s"])) for p in profiles]
    names = [p.profile for p in profiles]
    if len(set(names)) < len(names):
        raise ContractError([f"capacity spec: each profile may appear once, got {names}"])
    return CapacitySpec(
        name=obj["name"],
        building=Path(obj["building"]),
        profiles=tuple(profiles),
        strategies=tuple(obj["strategies"]),
        seeds=obj["seeds"],
        threshold=float(obj["threshold"]),
        tolerance=float(obj["tolerance"]),
        passenger_kg=float(obj.get("passenger_kg", 75)),
    )


def population(reqs: list[Request], rows: list[OutputRow], grid_ms: Sequence[int]) -> list[int]:
    """People in the system at each time: called and not yet delivered at the end of the chain."""
    done = {t.request_id: t.total_ms for t in passenger_times(reqs, rows)}
    arrive = sorted(r.time_ms for r in reqs)
    leave = sorted(r.time_ms + done[r.request_id] for r in reqs if r.request_id in done)
    return [bisect.bisect_right(arrive, t) - bisect.bisect_right(leave, t) for t in grid_ms]


def growth(
    reqs: list[Request], rows: list[OutputRow], duration_ms: int, rate_per_s: float
) -> float:
    """Least-squares slope of the population over the second half of the window, per arrival."""
    grid = list(range(duration_ms // 2, duration_ms + 1, GRID_MS))
    xs = [t / 1000 for t in grid]
    ys = population(reqs, rows, grid)
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sum(
        (x - mx) ** 2 for x in xs
    )
    return slope / rate_per_s


def sustainable(growths: Sequence[float | None], threshold: float) -> bool:
    ok = sum(g is not None and g <= threshold for g in growths)
    return 2 * ok > len(growths)


@cache
def _config(path: Path) -> SimulationConfig:
    return load_config(path)


def probe(spec: CapacitySpec, profile: TrafficProfile, strategy: str, load: float) -> Probe:
    config = _config(spec.building)
    scaled = profile.scaled(load)
    rate = arrivals_per_s(scaled, config)
    duration_ms = round(profile.duration_s * 1000)
    growths: list[float | None] = []
    ended, means = [], []
    for k in range(spec.seeds):
        reqs = generate(config, scaled, k)
        last = max((r.time_ms for r in reqs), default=0)
        # Only the arrival window is measured: stop just after it instead of draining a backlog.
        limits = Limits(drain_horizon_ms=max(1, duration_ms - last + 1))
        cars = build_cars(config, spec.passenger_kg)
        sim = Simulator(config, cars, make_allocator(strategy, cars), spec.passenger_kg, limits)
        result = sim.run(reqs)
        ended.append(result.end_reason)
        ok = result.end_reason in MEASURED
        growths.append(round(growth(reqs, result.rows, duration_ms, rate), 4) if ok else None)
        times = passenger_times(reqs, result.rows)
        if times:
            means.append(summarize(times)["total"]["mean"])
    return Probe(
        load=load,
        calls_per_min=round(rate * 60, 3),
        growth=tuple(growths),
        ended=tuple(ended),
        sustainable=sustainable(growths, spec.threshold),
        total_mean_s=round(sum(means) / len(means), 3) if means else None,
    )


def search(
    probe_at: Callable[[float], Probe], tolerance: float
) -> tuple[float, float, list[Probe]]:
    """(largest sustainable load, smallest unsustainable load, every probe by load)."""
    probes: dict[float, Probe] = {}

    def ok(load: float) -> bool:
        if load not in probes:
            probes[load] = probe_at(load)
        return probes[load].sustainable

    lo = hi = 1.0
    if ok(1.0):
        while ok(hi):
            lo, hi = hi, round(hi * STEP, 6)
            if hi > BOUND:
                raise ValueError(f"no unsustainable load up to {BOUND:g}x the profile's rate")
    else:
        while not ok(lo):
            hi, lo = lo, round(lo / STEP, 6)
            if lo < 1 / BOUND:
                raise ValueError(f"no sustainable load down to 1/{BOUND:g} of the profile's rate")
    while hi - lo > tolerance * (hi + lo):
        mid = round((lo + hi) / 2, 6)
        if ok(mid):
            lo = mid
        else:
            hi = mid
    return lo, hi, [probes[x] for x in sorted(probes)]


def _search_one(spec: CapacitySpec, key: tuple[str, str]) -> dict[str, Any]:
    name, strategy = key
    profile = next(p for p in spec.profiles if p.profile == name)
    lo, hi, probes = search(lambda load: probe(spec, profile, strategy, load), spec.tolerance)
    config = _config(spec.building)
    mid = round((lo + hi) / 2, 6)
    per_min = arrivals_per_s(profile.scaled(mid), config) * 60
    occupants = config.building.occupants
    return {
        "profile": name,
        "strategy": strategy,
        "lo_load": lo,
        "hi_load": hi,
        "load": mid,
        "calls_per_min": round(per_min, 3),
        "pct_occupants_per_5min": round(per_min * 5 / occupants * 100, 3) if occupants else None,
        "probes": [
            {
                "load": p.load,
                "calls_per_min": p.calls_per_min,
                "growth": list(p.growth),
                "ended": list(p.ended),
                "sustainable": p.sustainable,
                "total_mean_s": p.total_mean_s,
            }
            for p in probes
        ],
    }


def run(spec: CapacitySpec, jobs: int) -> dict[str, Any]:
    keys = [(p.profile, s) for p in spec.profiles for s in spec.strategies]
    if jobs <= 1:
        results = [_search_one(spec, k) for k in keys]
    else:
        with ProcessPoolExecutor(max_workers=min(jobs, len(keys))) as pool:
            results = list(pool.map(_search_one, repeat(spec), keys))
    return {
        "capacity_version": 1,
        "name": spec.name,
        "inputs": {"building": spec.building.as_posix(), "core_hash": core_hash()},
        "criterion": {
            "signal": "people in the system, sampled every 10 s",
            "window": "second half of the arrival window",
            "duration_s": spec.profiles[0].duration_s,
            "threshold": spec.threshold,
            "seeds": spec.seeds,
            "tolerance": spec.tolerance,
            "step": STEP,
        },
        "results": results,
    }


def format_table(data: dict[str, Any]) -> str:
    lines = [f"{'profile':<12} {'strategy':<14} {'load':>7} {'calls/min':>10} {'%/5min':>7}"]
    for r in data["results"]:
        pct = "—" if r["pct_occupants_per_5min"] is None else f"{r['pct_occupants_per_5min']:.1f}"
        lines.append(
            f"{r['profile']:<12} {r['strategy']:<14} {r['load']:>7.3f} "
            f"{r['calls_per_min']:>10.1f} {pct:>7}"
        )
    return "\n".join(lines)
