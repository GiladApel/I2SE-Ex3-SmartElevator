"""`elevsim explain RUN REQUEST_ID`: a passenger's journey and the table behind each choice of car.

The table is the one the viewer shows under "Technical details" (gui/lib.js `explainDecision`):
eligible cars first by cost, then the cars the filter removed.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from elevsim.contract import OutputRow, format_ms, read_output

COST_NOTE = {
    "marginal_cost": "Cost = the passenger's own trip + the total delay to passengers already "
    "assigned to that car (ADR-0005).",
}


@dataclass(frozen=True)
class Run:
    strategy: str
    rows: list[OutputRow]
    decisions: dict[str, dict[str, Any]]
    bounces: dict[str, dict[str, Any]]


@dataclass(frozen=True)
class Step:
    kind: str  # call | retry | pickup | bounce | dropoff
    t_ms: int
    request_id: str
    car: str
    floor: int
    detail: str = ""


@dataclass(frozen=True)
class Row:
    car: str
    chosen: bool
    eligible: bool
    pickup_in_ms: int | None
    own_ms: int | None
    delay_ms: int | None
    cost_ms: int | None
    reason: str = ""


@dataclass(frozen=True)
class Table:
    rows: list[Row]
    first: str | None
    saved_ms: int
    tie: bool
    relaxed: bool


def load_run(run_dir: Path) -> Run:
    """A run folder as `elevsim simulate` writes it: output.csv and trace.jsonl."""
    rows = read_output(run_dir / "output.csv")
    trace = run_dir / "trace.jsonl"
    if not trace.exists():
        raise ValueError(f"{trace} not found")
    records = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()]
    return Run(
        strategy=str(records[0]["strategy"]),
        rows=rows,
        decisions={r["request_id"]: r for r in records if r["type"] == "decision"},
        bounces={r["request_id"]: r for r in records if r["type"] == "bounce"},
    )


def base_id(request_id: str) -> str:
    return re.sub(r"-retry\d+$", "", request_id)


def _chain(run: Run, base: str) -> list[str]:
    ids = [base]
    while ids[-1] in run.bounces:
        ids.append(run.bounces[ids[-1]]["retry_request_id"])
    return ids


def journey(run: Run, request_id: str) -> list[Step]:
    """Call, pickup, bounce and retry, dropoff: in time order, across the whole retry chain."""
    base = base_id(request_id)
    by_id: dict[str, dict[str, OutputRow]] = {}
    for r in run.rows:
        by_id.setdefault(r.request_id, {})[r.event] = r
    if base not in by_id:
        raise ValueError(f"request {request_id} is not in this run")
    steps = []
    for rid in _chain(run, base):
        ev = by_id.get(rid, {})
        if "ASSIGN" in ev:
            a = ev["ASSIGN"]
            kind = "call" if rid == base else "retry"
            steps.append(Step(kind, a.time_ms, rid, a.elevator_id, a.floor))
        if "PICKUP" in ev:
            p = ev["PICKUP"]
            steps.append(Step("pickup", p.time_ms, rid, p.elevator_id, p.floor))
        if rid in run.bounces:
            b = run.bounces[rid]
            steps.append(Step("bounce", b["t_ms"], rid, b["elevator_id"], b["floor"], b["reason"]))
        if "DROPOFF" in ev:
            d = ev["DROPOFF"]
            steps.append(Step("dropoff", d.time_ms, rid, d.elevator_id, d.floor))
    return steps


def decision_table(d: dict[str, Any]) -> Table:
    rows = []
    for c in d["candidates"]:
        eta = c.get("pickup_eta_ms")
        rows.append(
            Row(
                car=c["elevator_id"],
                chosen=c["elevator_id"] == d["chosen"],
                eligible=c["eligible"],
                pickup_in_ms=None if eta is None else eta - d["t_ms"],
                own_ms=c.get("own_time_ms"),
                delay_ms=c.get("delay_others_ms"),
                cost_ms=c.get("cost_ms") if c["eligible"] else None,
                reason=c.get("filtered_reason", ""),
            )
        )
    ok = [r for r in rows if r.eligible]
    timed = [r for r in ok if r.pickup_in_ms is not None]
    first = min(timed, key=lambda r: r.pickup_in_ms or 0).car if timed else None
    chosen = next((r for r in ok if r.chosen), None)
    others = [r.cost_ms for r in ok if not r.chosen and r.cost_ms is not None]
    saved, tie = 0, False
    if chosen is not None and chosen.cost_ms is not None and others:
        saved, tie = min(others) - chosen.cost_ms, min(others) == chosen.cost_ms
    rows.sort(key=lambda r: (not r.eligible, r.cost_ms or 0))
    return Table(rows, first, saved, tie, bool(d["capacity_relaxed"]))


def _s(ms: int | None) -> str:
    return "-" if ms is None else f"{ms / 1000:.1f}"


def _summary(d: dict[str, Any], t: Table) -> str:
    chosen = d["chosen"]
    if t.tie:
        line = f"{chosen} ties with another car on cost; the tie-break chose it (ADR-0005)."
    elif t.first and t.first != chosen:
        line = (
            f"{t.first} would pick the passenger up first, but {chosen} costs less: it saves "
            f"{_s(t.saved_ms)} s over the next best."
        )
    else:
        line = f"{chosen} is both the fastest pickup and the lowest cost"
        line += f"; it saves {_s(t.saved_ms)} s over the next best." if t.saved_ms > 0 else "."
    if t.relaxed:
        line += " Every car would overflow, so the capacity filter was relaxed."
    return line


def format_decision(run: Run, d: dict[str, Any]) -> list[str]:
    out = [
        f"Decision for {d['request_id']} at {format_ms(d['t_ms'])} s ({d['strategy']}): "
        f"chose {d['chosen']} (* in the table)"
    ]
    if not d["candidates"]:
        return [*out, "  (this method keeps no cost table)"]
    t = decision_table(d)
    out += [
        "",
        "| Car | Pickup in (s) | Trip (s) | Delay to others (s) | Cost (s) |",
        "|---|---|---|---|---|",
    ]
    for r in t.rows:
        car = f"* {r.car}" if r.chosen else r.car
        cost = _s(r.cost_ms) if r.eligible else f"- ({r.reason or 'not eligible'})"
        out.append(f"| {car} | {_s(r.pickup_in_ms)} | {_s(r.own_ms)} | {_s(r.delay_ms)} | {cost} |")
    out += ["", _summary(d, t)]
    if d["strategy"] in COST_NOTE:
        out.append(COST_NOTE[d["strategy"]])
    return out


def format_explain(run: Run, request_id: str) -> str:
    steps = journey(run, request_id)
    base = base_id(request_id)
    call = steps[0]
    dst = next(r.dst for r in run.rows if r.request_id == base)
    out = [f"{base}: floor {call.floor} -> {dst}, {run.strategy}", ""]
    for s in steps:
        what = {
            "call": f"called; assigned {s.car}",
            "retry": f"called again as {s.request_id}; assigned {s.car}",
            "pickup": f"boarded {s.car}",
            "bounce": f"left {s.car} ({s.detail})",
            "dropoff": f"arrived with {s.car}",
        }[s.kind]
        out.append(f"  {format_ms(s.t_ms):>9} s  floor {s.floor:>3}  {what}")
    pickups = [s.t_ms for s in steps if s.kind == "pickup"]
    drop = steps[-1] if steps[-1].kind == "dropoff" else None
    if drop and pickups:
        total, ride = drop.t_ms - call.t_ms, drop.t_ms - pickups[-1]
        out.append(
            f"  wait {format_ms(total - ride)} s, ride {format_ms(ride)} s, "
            f"total {format_ms(total)} s"
        )
    else:
        out.append("  not delivered by the end of the run")
    for s in steps:
        if s.kind not in ("call", "retry") or s.request_id not in run.decisions:
            continue
        d = run.decisions[s.request_id]
        out += ["", *format_decision(run, d)]
        cand = next((c for c in d["candidates"] if c["elevator_id"] == d["chosen"]), None)
        done = next(
            (x for x in steps if x.request_id == s.request_id and x.kind == "dropoff"), None
        )
        if cand and done and "dropoff_eta_ms" in cand:
            out.append(
                f"{d['chosen']}: predicted dropoff {format_ms(cand['dropoff_eta_ms'])} s, "
                f"actual {format_ms(done.t_ms)} s."
            )
    return "\n".join(out)
