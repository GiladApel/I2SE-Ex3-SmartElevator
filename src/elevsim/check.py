"""End-of-run invariant checker (docs/TESTING.md section 2). Runs after every CLI simulation.

Works on the contract files alone (config, requests.csv, output.csv) plus the retry id scheme of
ADR-0008, so it can also check other simulators' outputs. Card C6 adds capacity and physical
travel bounds.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from elevsim.contract import ElevatorSpec, OutputRow, Request, SimulationConfig, format_ms

RETRY = re.compile(r"^(?P<base>.+)-retry(?P<k>\d+)$")


@dataclass(frozen=True)
class Violation:
    rule: str
    message: str

    def __str__(self) -> str:
        return f"[{self.rule}] {self.message}"


def chain_ids(base: str, rows_by_req: dict[str, list[OutputRow]]) -> list[str]:
    ids = [base]
    while f"{base}-retry{len(ids)}" in rows_by_req:
        ids.append(f"{base}-retry{len(ids)}")
    return ids


def check_run(
    config: SimulationConfig,
    requests: list[Request],
    rows: list[OutputRow],
    allow_incomplete: bool = False,
) -> list[Violation]:
    """`allow_incomplete` accepts unfinished chains when the run ended on a guard."""
    v: list[Violation] = []
    elevators = {e.id: e for e in config.building.elevators}
    by_id = {r.request_id: r for r in requests}

    prev_t = 0
    for i, row in enumerate(rows, start=2):
        if row.time_ms < prev_t:
            v.append(Violation("order", f"line {i}: time {format_ms(row.time_ms)} goes back"))
        prev_t = max(prev_t, row.time_ms)
        m = RETRY.match(row.request_id)
        base = m.group("base") if m else row.request_id
        if base not in by_id:
            v.append(Violation("unknown", f"line {i}: unknown request_id {row.request_id!r}"))

    rows_by_req: dict[str, list[OutputRow]] = defaultdict(list)
    for row in rows:
        rows_by_req[row.request_id].append(row)

    for req in requests:
        chain = chain_ids(req.request_id, rows_by_req)
        prev_assign = req.time_ms
        for n, rid in enumerate(chain):
            mine = rows_by_req.get(rid, [])
            events = [r.event for r in mine]
            last = n == len(chain) - 1
            complete = events == ["ASSIGN", "PICKUP", "DROPOFF"]
            if not last and events != ["ASSIGN"]:
                v.append(Violation("chain", f"{rid}: superseded by a retry but has {events}"))
                continue
            if last and not complete and not (allow_incomplete and events[:1] == ["ASSIGN"]):
                v.append(
                    Violation("triple", f"{rid}: events {events}, expected ASSIGN,PICKUP,DROPOFF")
                )
                continue
            v += _check_legs(req, rid, n, mine, prev_assign, elevators)
            prev_assign = mine[0].time_ms
    return v


def _check_legs(
    req: Request,
    rid: str,
    n: int,
    mine: list[OutputRow],
    prev_assign: int,
    elevators: dict[str, ElevatorSpec],
) -> list[Violation]:
    v: list[Violation] = []
    a = mine[0]
    if n == 0 and a.time_ms != req.time_ms:
        v.append(
            Violation(
                "assign-time",
                f"{rid}: ASSIGN at {format_ms(a.time_ms)}, request at {format_ms(req.time_ms)}",
            )
        )
    if n > 0 and a.time_ms < prev_assign:
        v.append(Violation("chain", f"{rid}: retry assigned before the request it replaces"))
    src = req.src if n == 0 else a.src
    if any(r.src != src or r.dst != req.dst for r in mine) or (n == 0 and a.src != req.src):
        v.append(Violation("columns", f"{rid}: src/dst differ from the request"))
    times = [r.time_ms for r in mine]
    if times != sorted(times):
        v.append(Violation("event-order", f"{rid}: ASSIGN <= PICKUP <= DROPOFF violated"))
    expected = [src, src, req.dst][: len(mine)]
    if [r.floor for r in mine] != expected:
        v.append(
            Violation(
                "floors",
                f"{rid}: floors {[r.floor for r in mine]}, expected {expected}",
            )
        )
    if len({r.elevator_id for r in mine}) != 1:
        v.append(Violation("same-car", f"{rid}: rows name different elevators"))
    e = elevators.get(a.elevator_id)
    if e is None:
        v.append(Violation("elevator", f"{rid}: unknown elevator {a.elevator_id!r}"))
    elif not (e.serves(src) and e.serves(req.dst)):
        v.append(Violation("rule 8", f"{rid}: {e.id} does not serve both {src} and {req.dst}"))
    return v
