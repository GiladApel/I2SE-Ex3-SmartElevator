"""End-of-run invariant checker (docs/TESTING.md section 2). Runs after every CLI simulation.

v1 (C1): invariants 1-3, 5, 7, 9. Card C6 adds retry chains, capacity and physical bounds.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from elevsim.contract import OutputRow, Request, SimulationConfig, format_ms


@dataclass(frozen=True)
class Violation:
    rule: str
    message: str

    def __str__(self) -> str:
        return f"[{self.rule}] {self.message}"


def check_run(
    config: SimulationConfig, requests: list[Request], rows: list[OutputRow]
) -> list[Violation]:
    v: list[Violation] = []
    elevators = {e.id: e for e in config.building.elevators}
    by_id = {r.request_id: r for r in requests}

    prev_t = 0
    for i, row in enumerate(rows, start=2):
        if row.time_ms < prev_t:
            v.append(Violation("order", f"line {i}: time {format_ms(row.time_ms)} goes back"))
        prev_t = max(prev_t, row.time_ms)
        if row.request_id not in by_id:
            v.append(Violation("unknown", f"line {i}: unknown request_id {row.request_id!r}"))

    rows_by_req: dict[str, list[OutputRow]] = defaultdict(list)
    for row in rows:
        rows_by_req[row.request_id].append(row)

    for req in requests:
        rid = req.request_id
        mine = rows_by_req.get(rid, [])
        events = [r.event for r in mine]
        if events != ["ASSIGN", "PICKUP", "DROPOFF"]:
            v.append(Violation("triple", f"{rid}: events {events}, expected ASSIGN,PICKUP,DROPOFF"))
            continue
        a, p, d = mine
        if a.time_ms != req.time_ms:
            v.append(
                Violation(
                    "assign-time",
                    f"{rid}: ASSIGN at {format_ms(a.time_ms)}, request at {format_ms(req.time_ms)}",
                )
            )
        if not a.time_ms <= p.time_ms <= d.time_ms:
            v.append(Violation("event-order", f"{rid}: ASSIGN <= PICKUP <= DROPOFF violated"))
        for r in mine:
            if (r.src, r.dst) != (req.src, req.dst):
                v.append(Violation("columns", f"{rid}: src/dst differ from the request"))
                break
        if (a.floor, p.floor, d.floor) != (req.src, req.src, req.dst):
            v.append(
                Violation(
                    "floors",
                    f"{rid}: floors {a.floor},{p.floor},{d.floor}, "
                    f"expected {req.src},{req.src},{req.dst}",
                )
            )
        if len({a.elevator_id, p.elevator_id, d.elevator_id}) != 1:
            v.append(Violation("same-car", f"{rid}: rows name different elevators"))
        e = elevators.get(a.elevator_id)
        if e is None:
            v.append(Violation("elevator", f"{rid}: unknown elevator {a.elevator_id!r}"))
        elif not (e.serves(req.src) and e.serves(req.dst)):
            v.append(
                Violation("rule 8", f"{rid}: {e.id} does not serve both {req.src} and {req.dst}")
            )
    return v
