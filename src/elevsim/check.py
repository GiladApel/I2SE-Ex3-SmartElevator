"""End-of-run invariant checker (docs/TESTING.md section 2). Runs after every CLI simulation.

Works on the contract files alone (config, requests.csv, output.csv) plus the retry id scheme of
ADR-0008 and the capacity rule of ADR-0007, so it can also check other simulators' outputs.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from elevsim.contract import ElevatorSpec, OutputRow, Request, SimulationConfig, format_ms
from elevsim.motion import build_tables, effective_capacity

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
    passenger_kg: float = 75.0,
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

    stopped_ms = rows[-1].time_ms if rows else 0
    for req in requests:
        chain = chain_ids(req.request_id, rows_by_req)
        if allow_incomplete and req.request_id not in rows_by_req and req.time_ms >= stopped_ms:
            continue  # the guard ended the run before this call arrived
        prev_assign = req.time_ms
        for n, rid in enumerate(chain):
            mine = rows_by_req.get(rid, [])
            events = [r.event for r in mine]
            last = n == len(chain) - 1
            complete = events == ["ASSIGN", "PICKUP", "DROPOFF"]
            # Superseded: bounced (ASSIGN) or evacuated by an outage (ASSIGN, PICKUP).
            if not last and events not in (["ASSIGN"], ["ASSIGN", "PICKUP"]):
                v.append(Violation("chain", f"{rid}: superseded by a retry but has {events}"))
                continue
            if last and not complete and not (allow_incomplete and events[:1] == ["ASSIGN"]):
                v.append(
                    Violation("triple", f"{rid}: events {events}, expected ASSIGN,PICKUP,DROPOFF")
                )
                continue  # pragma: no mutate (the last leg: break ends the loop the same way)
            v += _check_legs(req, rid, n, mine, prev_assign, elevators)
            prev_assign = mine[0].time_ms
    v += _check_capacity(config, rows, rows_by_req, passenger_kg)
    v += _check_travel(config, rows)
    return v


def _check_capacity(
    config: SimulationConfig,
    rows: list[OutputRow],
    rows_by_req: dict[str, list[OutputRow]],
    passenger_kg: float,
) -> list[Violation]:
    """Occupancy rebuilt from the rows never exceeds min(persons, kg / passenger_kg).

    An evacuated rider (PICKUP, then a retry) leaves at the retry's ASSIGN time. At equal times,
    exits (-1) sort before boardings (+1)."""
    cap = {e.id: effective_capacity(e, passenger_kg) for e in config.building.elevators}
    changes: list[tuple[int, str, int]] = []  # (time, car, delta)
    for row in rows:
        if row.event == "PICKUP":
            changes.append((row.time_ms, row.elevator_id, +1))
        elif row.event == "DROPOFF":
            changes.append((row.time_ms, row.elevator_id, -1))
    for rid, mine in rows_by_req.items():
        if [r.event for r in mine] == ["ASSIGN", "PICKUP"]:
            m = RETRY.match(rid)
            k = int(m.group("k")) + 1 if m else 1
            base = m.group("base") if m else rid
            nxt = rows_by_req.get(f"{base}-retry{k}")
            if nxt:
                changes.append((nxt[0].time_ms, mine[1].elevator_id, -1))
    load: dict[str, int] = defaultdict(int)
    for t, car, delta in sorted(changes):
        load[car] += delta
        if car in cap and load[car] > cap[car]:
            return [
                Violation("capacity", f"{car} carries {load[car]} > {cap[car]} at {format_ms(t)}")
            ]
    return []


def _check_travel(config: SimulationConfig, rows: list[OutputRow]) -> list[Violation]:
    """Visible stops of a car on different floors are at least door_close + travel + door_open
    apart; the first one at least travel + door_open after t = 0."""
    specs = {e.id: e for e in config.building.elevators}
    tables = {e.id: build_tables(e)[0] for e in config.building.elevators}
    last: dict[str, tuple[int, int]] = {}
    for row in rows:
        if row.event == "ASSIGN" or row.elevator_id not in specs:
            continue
        e = specs[row.elevator_id]
        travel = tables[e.id]
        prev = last.get(e.id)
        dist = abs(row.floor - (e.initial_floor if prev is None else prev[1]))
        if dist >= len(travel):
            continue  # not a floor of this building: the floors rule reports it
        if prev is None:
            if dist and row.time_ms < travel[dist] + e.door_open_ms:
                return [Violation("physics", f"{e.id} reached {row.floor} too early")]
        elif prev[1] != row.floor:
            need = e.door_close_ms + travel[dist] + e.door_open_ms
            if row.time_ms - prev[0] < need:
                return [
                    Violation(
                        "physics",
                        f"{e.id} went {prev[1]} -> {row.floor} in "
                        f"{format_ms(row.time_ms - prev[0])} s, needs {format_ms(need)} s",
                    )
                ]
        last[e.id] = (row.time_ms, row.floor)
    return []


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
