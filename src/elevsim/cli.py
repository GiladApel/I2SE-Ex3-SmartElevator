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

from elevsim import REPO_ROOT
from elevsim.alloc import CORE_STRATEGIES, STRATEGIES, LinkConfig, RemoteAllocator, make_allocator
from elevsim.capacity import format_table as format_capacity
from elevsim.capacity import format_whatif, load_capacity, load_whatif, run_whatif
from elevsim.capacity import run as capacity_run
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
from elevsim.explain import format_explain, load_run
from elevsim.gen import generate_uniform
from elevsim.live import replay
from elevsim.metrics import passenger_times, summarize
from elevsim.parity import capture, open_target, query, report, to_markdown
from elevsim.provenance import core_hash, sha256_file
from elevsim.report import stale
from elevsim.report import write as write_report
from elevsim.report.scenarios import build_all
from elevsim.runconfig import load_run_config, resolve_outages
from elevsim.sim.engine import Limits, Simulator, build_cars
from elevsim.traffic import generate, load_profile
from elevsim.transport import TransportError, open_transport
from elevsim.transport.mockboard import MockBoard
from elevsim.transport.tcp import DEFAULT_PORT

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
    args.link = LinkConfig(args.remote) if args.remote else None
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
    args.link = args.link or rc.remote
    return rc.outages, rc.limits


def _cmd_simulate(args: argparse.Namespace) -> int:
    started = time.perf_counter()
    raw_outages, limits = _apply_run_config(args)
    args.strategy = args.strategy or "marginal_cost"
    args.passenger_kg = args.passenger_kg or 75.0
    config = load_config(args.config)
    reqs = read_requests(args.requests, config)
    cars = build_cars(config, args.passenger_kg)
    allocator = make_allocator(args.strategy, cars, args.link)
    outages = resolve_outages(raw_outages, config)
    sim = Simulator(config, cars, allocator, args.passenger_kg, limits, outages)
    try:
        result = sim.run(reqs)
    finally:
        if isinstance(allocator, RemoteAllocator):
            allocator.close()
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
    if isinstance(allocator, RemoteAllocator):
        _add_link(summary, args.link.uri, allocator)
    (out_dir / "summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    total = metrics["total"]
    print(
        f"{args.strategy}: {len(reqs)} requests, {result.stops} stops, "
        f"total time mean {total['mean']:.3f} s, p95 {total['p95']:.3f} s -> {out_dir}"
    )
    return _report_check(violations)


def _add_link(summary: dict[str, Any], uri: str, allocator: RemoteAllocator) -> None:
    st = allocator.stats
    summary["link"] = {
        "uri": uri,
        "remote_answers": st.remote_answers,
        "fallbacks": [{"reason": k, "count": v} for k, v in sorted(st.fallbacks.items())],
        "parity_compared": st.parity_compared,
        "parity_mismatches": st.parity_mismatches,
    }
    if st.rtt_ms:
        rtt = sorted(st.rtt_ms)
        summary["env"]["link_rtt_ms"] = {
            "median": round(rtt[len(rtt) // 2], 3),
            "max": round(rtt[-1], 3),
        }
    fallbacks = sum(st.fallbacks.values())
    print(
        f"link {uri}: {st.remote_answers} answered by the board, {fallbacks} fallbacks, "
        f"{st.parity_mismatches} parity mismatches"
    )


def _cmd_parity(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    reqs = read_requests(args.requests, config)
    configure, msgs = capture(config, reqs, args.strategy)
    runs = []
    for name in args.targets.split(","):
        target = open_target(name)
        try:
            runs.append(query(name, target, configure, msgs, args.timeout_ms))
        finally:
            target.close()
    rep = report(Path(args.requests).name, args.strategy, msgs, runs)
    out_dir: Path = args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{Path(args.requests).stem}__{args.strategy}"
    (out_dir / f"{stem}.json").write_text(
        json.dumps(rep, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    md = to_markdown(rep)
    (out_dir / f"{stem}.md").write_text(md, encoding="utf-8", newline="\n")
    print(md, end="")
    return EXIT_OK if rep["passed"] else EXIT_CHECK_FAILED


def _cmd_board(args: argparse.Namespace) -> int:
    if args.action == "serve-mock":
        board = MockBoard(args.port, host="0.0.0.0")
        print(f"mock board on port {board.port} (Ctrl-C to stop)")
        board.serve_until_interrupted()
        return EXIT_OK
    if args.uri is None:
        raise ValueError("board ping needs a URI, e.g. tcp:elevcore.local or serial:COM5")
    transport = open_transport(args.uri)
    try:
        started = time.perf_counter()
        reply = transport.call({"v": 1, "type": "hello", "seq": 1}, 2000)
        rtt = (time.perf_counter() - started) * 1000
    finally:
        transport.close()
    if reply.get("type") != "hello_ok":
        raise TransportError(f"unexpected reply {reply}")
    same = "core_hash matches" if reply["core_hash"] == core_hash() else "core_hash DIFFERS"
    print(f"{args.uri}: proto {reply['proto']}, core_hash {reply['core_hash']} ({same} core/)")
    print(f"round trip {rtt:.1f} ms")
    return EXIT_OK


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


def _write_capacity(
    out: Path | None, name: str, file: str, data: dict[str, Any], started: float, jobs: int
) -> None:
    data["env"] = {
        "wall_time_s": round(time.perf_counter() - started, 3),
        "jobs": jobs,
        "python": platform.python_version(),
        "platform": platform.platform(),
    }
    out_dir = out or Path("results") / "capacity" / name
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / file).write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{data['env']['wall_time_s']:.1f} s with {jobs} jobs -> {out_dir}")


def _cmd_capacity(args: argparse.Namespace) -> int:
    started = time.perf_counter()
    spec = load_capacity(args.spec)
    jobs = args.jobs or os.cpu_count() or 1
    data = capacity_run(spec, jobs)
    _write_capacity(args.out, spec.name, "capacity.json", data, started, jobs)
    print(format_capacity(data))
    return EXIT_OK


def _cmd_whatif(args: argparse.Namespace) -> int:
    started = time.perf_counter()
    spec = load_whatif(args.spec)
    jobs = args.jobs or os.cpu_count() or 1
    data = run_whatif(spec, jobs)
    _write_capacity(args.out, spec.name, "whatif.json", data, started, jobs)
    print(format_whatif(data))
    return EXIT_OK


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


def _cmd_replay(args: argparse.Namespace) -> int:
    session: Path = args.session
    until, results = replay(session, args.out or Path("results") / "runs" / session.stem)
    ok = True
    for r in results:
        if r.first_difference is None:
            print(f"{r.strategy}: same {r.rows} rows up to {until / 1000:.3f} s")
        else:
            ok = False
            print(f"{r.strategy}: differs at output.csv line {r.first_difference}")
    return EXIT_OK if ok else EXIT_CHECK_FAILED


def _cmd_explain(args: argparse.Namespace) -> int:
    print(format_explain(load_run(args.run), args.request_id))
    return EXIT_OK


def _cmd_report(args: argparse.Namespace) -> int:
    root: Path = args.root
    if args.scenarios is not None:
        for line in build_all(root, root / "gui", args.scenarios):
            print(line)
    current = core_hash()
    for rel in stale(root, current):
        print(f"warning: {rel} was computed with an older core; rerun the command that wrote it")
    changed = write_report(root, current, args.check)
    for rel in changed:
        print(f"{'out of date' if args.check else 'wrote'}: {rel}")
    if args.check and changed:
        return EXIT_CHECK_FAILED
    print(f"report: {'up to date' if not changed else f'{len(changed)} file(s) written'}")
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
    s.add_argument(
        "--remote", help="board link: loopback, host, mock[:PORT], tcp:HOST[:PORT], serial:PORT"
    )
    s.add_argument("--out", type=Path)
    s.set_defaults(func=_cmd_simulate)

    q = sub.add_parser("parity", help="send one run's decisions to several targets, compare")
    q.add_argument("--config", type=Path, required=True)
    q.add_argument("--requests", type=Path, required=True)
    q.add_argument("--strategy", choices=CORE_STRATEGIES, default="marginal_cost")
    q.add_argument("--targets", default="local,loopback,host,mock", help="comma-separated")
    q.add_argument("--timeout-ms", type=int, default=2000)
    q.add_argument("--out", type=Path, default=Path("results") / "parity")
    q.set_defaults(func=_cmd_parity)

    b = sub.add_parser("board", help="mock board server, or check a board link")
    b.add_argument("action", choices=["serve-mock", "ping"])
    b.add_argument("uri", nargs="?", help="ping: the board's URI")
    b.add_argument("--port", type=int, default=DEFAULT_PORT, help="serve-mock: TCP port")
    b.set_defaults(func=_cmd_board)

    e = sub.add_parser("compare", help="paired runs of an experiment: win counts, sign test")
    e.add_argument("--experiment", type=Path, required=True)
    e.add_argument("--jobs", type=int, help="worker processes (default: CPU count)")
    e.add_argument("--out", type=Path, help="default: results/experiments/<name>")
    e.set_defaults(func=_cmd_compare)

    k = sub.add_parser("capacity", help="the highest sustainable arrival rate (ADR-0017)")
    k.add_argument("--spec", type=Path, required=True, help="capacity spec, configs/capacity/")
    k.add_argument("--jobs", type=int, help="worker processes (default: CPU count)")
    k.add_argument("--out", type=Path, help="default results/capacity/<name>")
    k.set_defaults(func=_cmd_capacity)

    w = sub.add_parser("whatif", help="one method's capacity on variants of the building (C16)")
    w.add_argument("--spec", type=Path, required=True, help="what-if spec, configs/capacity/")
    w.add_argument("--jobs", type=int, help="worker processes (default: CPU count)")
    w.add_argument("--out", type=Path, help="default results/capacity/<name>")
    w.set_defaults(func=_cmd_whatif)

    y = sub.add_parser("replay", help="check a session exported from the live viewer (ADR-0018)")
    y.add_argument("session", type=Path, help="live-session.json from the viewer's Live tab")
    y.add_argument("--out", type=Path, help="folder for its requests.csv")
    y.set_defaults(func=_cmd_replay)

    x = sub.add_parser("explain", help="a passenger's journey and the table behind each choice")
    x.add_argument("run", type=Path, help="run folder with output.csv and trace.jsonl")
    x.add_argument("request_id", help="e.g. R41 (a retry id explains the whole passenger)")
    x.set_defaults(func=_cmd_explain)

    r = sub.add_parser("report", help="rebuild README sections, evidence.json and the chart")
    r.add_argument("--check", action="store_true", help="fail if a generated file is stale")
    r.add_argument(
        "--scenarios", nargs="*", metavar="ID", help="first rebuild the viewer runs (all if none)"
    )
    r.add_argument("--root", type=Path, default=REPO_ROOT, help=argparse.SUPPRESS)
    r.set_defaults(func=_cmd_report)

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
