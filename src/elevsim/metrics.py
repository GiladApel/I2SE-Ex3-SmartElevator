"""Passenger metrics from output rows (contract §12), per retry chain (ADR-0008):
total = final DROPOFF - original ASSIGN, ride = time between the last PICKUP and DROPOFF,
wait = total - ride."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass

from elevsim.check import chain_ids
from elevsim.contract import OutputRow, Request


@dataclass(frozen=True)
class PassengerTime:
    request_id: str
    total_ms: int
    wait_ms: int
    ride_ms: int
    retries: int


@dataclass(frozen=True)
class Stats:
    mean: float
    p95: float
    max: float

    def as_dict(self) -> dict[str, float]:
        return {"mean": self.mean, "p95": self.p95, "max": self.max}


def passenger_times(requests: list[Request], rows: list[OutputRow]) -> list[PassengerTime]:
    """One entry per delivered passenger."""
    by_req: dict[str, list[OutputRow]] = defaultdict(list)
    for r in rows:
        by_req[r.request_id].append(r)
    out = []
    for req in requests:
        chain = chain_ids(req.request_id, by_req)
        last = {r.event: r.time_ms for r in by_req.get(chain[-1], [])}
        if "DROPOFF" not in last or "PICKUP" not in last:
            continue
        total = last["DROPOFF"] - req.time_ms
        ride = last["DROPOFF"] - last["PICKUP"]
        out.append(PassengerTime(req.request_id, total, total - ride, ride, len(chain) - 1))
    return out


def stats_s(values_ms: list[int]) -> Stats:
    """Mean, nearest-rank p95 and max, in seconds rounded to 1 ms."""
    if not values_ms:
        return Stats(0.0, 0.0, 0.0)
    s = sorted(values_ms)
    p95 = s[max(0, math.ceil(0.95 * len(s)) - 1)]
    mean = sum(s) / len(s)
    return Stats(round(mean / 1000, 3), p95 / 1000, s[-1] / 1000)


def summarize(times: list[PassengerTime]) -> dict[str, dict[str, float]]:
    return {
        "total": stats_s([t.total_ms for t in times]).as_dict(),
        "wait": stats_s([t.wait_ms for t in times]).as_dict(),
        "ride": stats_s([t.ride_ms for t in times]).as_dict(),
    }
