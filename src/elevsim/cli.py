"""`elevsim` command line (DESIGN.md section 7). Every `simulate` ends with the checker."""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from elevsim.alloc import STRATEGIES, make_allocator
from elevsim.carmodel import CarStatic
from elevsim.check import check_run
from elevsim.contract import (
    ContractError,
    SimulationConfig,
    load_config,
    read_output,
    read_requests,
    write_output,
    write_requests,
)
from elevsim.experiments.paired import (
    cells,
    compare,
    format_report,
    load_experiment,
    run_cells,
    write_results,
)
from elevsim.gen import generate_uniform
from elevsim.metrics import passenger_times, summarize
from elevsim.provenance import core_hash, sha256_file
from elevsim.runconfig import load_run_config, resolve_outages
from elevsim.sim.engine import Limits, Simulator, build_cars
from elevsim.traffic import generate, load_profile

EXIT_OK = 0
EXIT_CHECK_FAILED = 1
EXIT_BAD_INPUT = 2


def _cmd_validate(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    print(f"config OK: {config.building.name}, {len(config.building.elevators)} elevators")
    if args.requests:
        reqs = read_requests(args.requests, config)
        print(f"requests OK: {len(reqs)} rows")
    if args.output:
        rows = read_output(args.output)
        print(f"output OK: {len(rows)} rows")
    return EXIT_OK


def _cmd_generate(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    if args.traffic is None:
        reqs = generate_uniform(config, args.n, args.duration or 600, args.k)
    else:
        profile = load_profile(args.traffic).scaled(args.load)
        if args.duration is not None:
            profile = replace(profile, duration_s=args.duration)
        reqs = generate(config, profile, args.k)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    write_requests(args.out, reqs)
    print(f"wrote {len(reqs)} requests to {args.out}")
    return EXIT_OK


def _apply_run_config(args: argparse.Namespace) -> tuple[list[dict[str, Any]], Limits]:
    """--run fills the simulate arguments from a run config (flags given explicitly win)."""
    if args.run is None:
        if args.config is None or args.requests is None or args.out is None:
            raise ValueError("simulate needs --run, or --config, --requests and --out")
        return [], Limits()
    rc = load_run_config(args.run)
    args.config = args.config or rc.contract_config
    args.requests = args.requests or rc.requests
    args.strategy = args.strategy or rc.strategy
    args.passenger_kg = args.passenger_kg or rc.passenger_kg
    args.name = args.name or rc.name
    args.out = args.out or rc.output_dir or Path("results") / "runs" / rc.name
    return rc.outages, rc.limits


def _cmd_simulate(args: argparse.Namespace) -> int:
    started = time.perf_counter()
    raw_outages, limits = _apply_run_config(args)
    args.strategy = args.strategy or "marginal_cost"
    args.passenger_kg = args.passenger_kg or 75.0
    config = load_config(args.config)
    reqs = read_requests(args.requests, config)
    cars = build_cars(config, args.passenger_kg)
    allocator = make_allocator(args.strategy, cars)
    outages = resolve_outages(raw_outages, config)
    sim = Simulator(config, cars, allocator, args.passenger_kg, limits, outages)
    result = sim.run(reqs)
    out_dir: Path = args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    write_output(out_dir / "output.csv", result.rows)
    _write_trace(out_dir / "trace.jsonl", args, config, cars, result.trace)
    violations = check_run(
        config, reqs, result.rows, allow_incomplete=not result.drained,
        passenger_kg=args.passenger_kg,
    )  # fmt: skip
    metrics = summarize(passenger_times(reqs, result.rows))
    summary: dict[str, object] = {
        "summary_version": 1,
        "run_name": args.name or out_dir.name,
        "strategy": args.strategy,
        "inputs": {
            "contract_config": Path(args.config).as_posix(),
            "contract_config_sha256": config.sha256,
            "requests": Path(args.requests).as_posix(),
            "requests_sha256": sha256_file(args.requests),
            "core_hash": core_hash(),
        },
        "counts": {
            "passengers": result.passengers,
            "requests_total": result.passengers + result.retries,
            "delivered": result.delivered,
            "stops": result.stops,
            "bounces": result.bounces,
            "retries": result.retries,
            "outage_evacuations": result.evacuations,
            "capacity_relaxed": 0,
            "events": result.events,
        },
        "metrics_s": metrics,
        "check": {"passed": not violations, "violations": len(violations)}
        | ({"first_violation": str(violations[0])} if violations else {}),
        "drained": result.drained,
        "end_reason": result.end_reason,
        "sim_end_s": result.sim_end_ms / 1000,
        "env": {
            "wall_time_s": round(time.perf_counter() - started, 3),
            "python": platform.python_version(),
            "platform": platform.platform(),
        },
    }
    (out_dir / "summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    total = metrics["total"]
    print(
        f"{args.strategy}: {len(reqs)} requests, {result.stops} stops, "
        f"total time mean {total['mean']:.3f} s, p95 {total['p95']:.3f} s -> {out_dir}"
    )
    return _report_check(violations)


def _write_trace(
    path: Path,
    args: argparse.Namespace,
    config: SimulationConfig,
    cars: Sequence[CarStatic],
    records: list[dict[str, Any]],
) -> None:
    """trace.jsonl: a run header, then the engine's records (schemas/trace.schema.json)."""
    header = {
        "type": "run_header",
        "trace_version": 1,
        "run_name": args.name or Path(args.out).name,
        "strategy": args.strategy,
        "contract_config_sha256": config.sha256,
        "requests_sha256": sha256_file(args.requests),
        "core_hash": core_hash(),
        "cars": [
            {
                "elevator_id": c.eid,
                "floors": c.floors,
                "initial_floor": e.initial_floor,
                "capacity": c.capacity,
                "door_open_ms": c.door_open_ms,
                "door_close_ms": c.door_close_ms,
                "max_speed_floors_per_s": e.max_speed,
                "acceleration_floors_per_s2": e.accel,
            }
            for c, e in zip(cars, config.building.elevators, strict=True)
        ],
    }
    lines = [json.dumps(r, separators=(",", ":")) for r in [header, *records]]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _cmd_compare(args: argparse.Namespace) -> int:
    started = time.perf_counter()
    exp = load_experiment(args.experiment)
    jobs = args.jobs or os.cpu_count() or 1
    runs = run_cells(exp, cells(exp), jobs)
    comparison = compare(exp, runs)
    comparison["env"] = {
        "wall_time_s": round(time.perf_counter() - started, 3),
        "jobs": jobs,
        "python": platform.python_version(),
        "platform": platform.platform(),
    }
    out_dir: Path = args.out or Path("results") / "experiments" / exp.name
    write_results(out_dir, runs, comparison)
    print(format_report(comparison))
    print(f"{comparison['env']['wall_time_s']:.1f} s with {jobs} jobs -> {out_dir}")
    return EXIT_CHECK_FAILED if comparison["check_violations"] else EXIT_OK


def _cmd_check(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    reqs = read_requests(args.requests, config)
    return _report_check(check_run(config, reqs, read_output(args.output)))


def _cmd_metrics(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    reqs = read_requests(args.requests, config)
    times = passenger_times(reqs, read_output(args.output))
    print(json.dumps(summarize(times), indent=2))
    return EXIT_OK


def _report_check(violations: Sequence[object]) -> int:
    if violations:
        print(f"check: FAIL ({len(violations)} violations); first: {violations[0]}")
        return EXIT_CHECK_FAILED
    print("check: PASS")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="elevsim", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    v = sub.add_parser("validate", help="validate a contract config (and CSV files)")
    v.add_argument("config", type=Path)
    v.add_argument("--requests", type=Path)
    v.add_argument("--output", type=Path)
    v.set_defaults(func=_cmd_validate)

    g = sub.add_parser("generate", help="generate requests.csv from a contract config")
    g.add_argument("--config", type=Path, required=True)
    g.add_argument("--traffic", type=Path, help="traffic profile (Poisson); default: uniform")
    g.add_argument("--load", type=float, default=1.0, help="load factor for --traffic")
    g.add_argument("--n", type=int, default=50, help="number of requests (uniform only)")
    g.add_argument("--duration", type=int, help="arrival window in seconds")
    g.add_argument("--k", type=int, default=0, help="replicate index")
    g.add_argument("--out", type=Path, required=True)
    g.set_defaults(func=_cmd_generate)

    s = sub.add_parser("simulate", help="simulate, write output.csv + summary.json, check")
    s.add_argument("--run", type=Path, help="run config (schemas/run-config.schema.json)")
    s.add_argument("--config", type=Path)
    s.add_argument("--requests", type=Path)
    s.add_argument("--strategy", choices=STRATEGIES)
    s.add_argument("--passenger-kg", type=float)
    s.add_argument("--name")
    s.add_argument("--out", type=Path)
    s.set_defaults(func=_cmd_simulate)

    e = sub.add_parser("compare", help="paired runs of an experiment: win counts, sign test")
    e.add_argument("--experiment", type=Path, required=True)
    e.add_argument("--jobs", type=int, help="worker processes (default: CPU count)")
    e.add_argument("--out", type=Path, help="default: results/experiments/<name>")
    e.set_defaults(func=_cmd_compare)

    for name, func, helptext in (
        ("check", _cmd_check, "run the invariant checker on an output.csv"),
        ("metrics", _cmd_metrics, "print total/wait/ride statistics"),
    ):
        c = sub.add_parser(name, help=helptext)
        c.add_argument("--config", type=Path, required=True)
        c.add_argument("--requests", type=Path, required=True)
        c.add_argument("--output", type=Path, required=True)
        c.set_defaults(func=func)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        code: int = args.func(args)
    except ContractError as exc:
        for e in exc.errors:
            print(f"error: {e}", file=sys.stderr)
        return EXIT_BAD_INPUT
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_BAD_INPUT
    return code


if __name__ == "__main__":
    sys.exit(main())
