"""Equivalence report (TESTING.md section 4). Every allocate message of a local run, with the
snapshot it carried, is sent to each target; the answers (chosen car and costs) are compared with
the first target's. Pass: every target answers every request, with no mismatch."""

from __future__ import annotations

import statistics
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from elevsim import corelib
from elevsim.alloc import Decision, LocalAllocator, allocate_msg
from elevsim.carmodel import CarSnapshot
from elevsim.contract import Request, SimulationConfig
from elevsim.sim.engine import Simulator, build_cars
from elevsim.transport import Transport, TransportError, TransportTimeoutError, open_transport

CONFIG_ID = "parity"
MAX_SHOWN = 5


class LocalTarget:
    """The in-process session with `explain`, exactly as LocalAllocator calls it."""

    def __init__(self) -> None:
        self._session = corelib.load().session()

    def call(self, msg: dict[str, Any], timeout_ms: int) -> dict[str, Any]:
        return self._session.handle({**msg, "explain": True} if msg["type"] == "allocate" else msg)

    def close(self) -> None:
        self._session.close()


def open_target(name: str, connect_timeout_ms: int = 2000) -> Transport:
    return LocalTarget() if name == "local" else open_transport(name, connect_timeout_ms)


def capture(
    config: SimulationConfig, requests: list[Request], strategy: str, passenger_kg: float = 75.0
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The configure message and every allocate message of a local run of `strategy`."""
    cars = build_cars(config, passenger_kg)
    local = LocalAllocator(strategy, cars)
    msgs: list[dict[str, Any]] = []

    class Capture:
        name = strategy

        def allocate(self, request: Request, snaps: Sequence[CarSnapshot], now_ms: int) -> Decision:
            msg = allocate_msg(request, snaps, now_ms, strategy, len(msgs) + 2)
            msgs.append(msg | {"config_id": CONFIG_ID})
            return local.allocate(request, snaps, now_ms)

    Simulator(config, cars, Capture(), passenger_kg).run(requests)
    configure = {
        "v": 1,
        "type": "configure",
        "seq": 1,
        "config_id": CONFIG_ID,
        "cars": [c.to_config() for c in cars],
    }
    return configure, msgs


@dataclass
class TargetRun:
    name: str
    answers: list[dict[str, Any] | None] = field(default_factory=list)
    failures: Counter[str] = field(default_factory=Counter)
    rtt_ms: list[float] = field(default_factory=list)
    compute_us: list[int] = field(default_factory=list)


def query(
    name: str,
    target: Transport,
    configure: dict[str, Any],
    msgs: list[dict[str, Any]],
    timeout_ms: int,
) -> TargetRun:
    run = TargetRun(name)
    try:  # the protocol's handshake: hello, then configure (as RemoteAllocator does)
        hello = target.call({"v": 1, "type": "hello", "seq": 0}, timeout_ms)
        ok = hello.get("type") == "hello_ok"
        ok = ok and target.call(configure, timeout_ms).get("type") == "configure_ok"
    except TransportError:
        ok = False
    for msg in msgs:
        if not ok:
            run.failures["not_configured"] += 1
            run.answers.append(None)
            continue
        started = time.perf_counter()
        try:
            reply = target.call(msg, timeout_ms)
        except TransportTimeoutError:
            run.failures["timeout"] += 1
            run.answers.append(None)
            continue
        except TransportError:
            run.failures["disconnected"] += 1
            run.answers.append(None)
            continue
        run.rtt_ms.append((time.perf_counter() - started) * 1000)
        if reply.get("type") != "allocation":
            run.failures["error_reply"] += 1
            run.answers.append(None)
            continue
        run.answers.append(
            {"elevator_id": reply["response"]["elevator_id"], "costs_ms": reply["costs_ms"]}
        )
        if reply.get("compute_us"):  # 0: in process, where the core has no clock
            run.compute_us.append(reply["compute_us"])
    return run


def _spread(values: Sequence[float]) -> dict[str, float] | None:
    if not values:
        return None
    return {"median": round(statistics.median(values), 3), "max": round(max(values), 3)}


def report(
    requests_name: str, strategy: str, msgs: list[dict[str, Any]], runs: list[TargetRun]
) -> dict[str, Any]:
    base = runs[0]
    shown: list[dict[str, Any]] = []
    targets = []
    for run in runs:
        mismatches = 0
        for msg, want, got in zip(msgs, base.answers, run.answers, strict=True):
            if want is None or got is None or want == got:
                continue
            mismatches += 1
            if len(shown) < MAX_SHOWN:
                rid = msg["request"]["request_id"]
                shown.append({"target": run.name, "request_id": rid, "expected": want, "got": got})
        targets.append(
            {
                "target": run.name,
                "answered": sum(a is not None for a in run.answers),
                "failures": [{"reason": k, "count": v} for k, v in sorted(run.failures.items())],
                "mismatches": mismatches,
                "rtt_ms": _spread(run.rtt_ms),
                "compute_us": _spread(run.compute_us),
            }
        )
    passed = all(t["mismatches"] == 0 and t["answered"] == len(msgs) for t in targets)
    return {
        "parity_version": 1,
        "requests": requests_name,
        "strategy": strategy,
        "compared": len(msgs),
        "baseline": base.name,
        "targets": targets,
        "first_mismatches": shown,
        "passed": passed,
    }


def to_markdown(rep: dict[str, Any]) -> str:
    def spread(s: dict[str, float] | None, unit: str) -> str:
        return "-" if s is None else f"{s['median']:g} / {s['max']:g} {unit}"

    lines = [
        f"# Parity report: `{rep['requests']}`, `{rep['strategy']}`",
        "",
        f"**{'PASS' if rep['passed'] else 'FAIL'}**: {rep['compared']} allocate calls "
        f"(requests and retries) compared with `{rep['baseline']}` (chosen car and `costs_ms`).",
        "",
        "| Target | Answered | Mismatches | Failures | Round trip (median / max) "
        "| Board compute (median / max) |",
        "|---|---|---|---|---|---|",
    ]
    for t in rep["targets"]:
        failures = ", ".join(f"{f['reason']} {f['count']}" for f in t["failures"]) or "0"
        lines.append(
            f"| `{t['target']}` | {t['answered']} | {t['mismatches']} | {failures} "
            f"| {spread(t['rtt_ms'], 'ms')} | {spread(t['compute_us'], 'us')} |"
        )
    if rep["first_mismatches"]:
        lines += ["", f"First {len(rep['first_mismatches'])} mismatches:", ""]
        lines += [
            f"- `{m['target']}` {m['request_id']}: expected {m['expected']}, got {m['got']}"
            for m in rep["first_mismatches"]
        ]
    return "\n".join(lines) + "\n"
