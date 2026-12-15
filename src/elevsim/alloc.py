"""Allocator interface (DESIGN.md section 5): the simulator cannot tell implementations apart."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from elevsim import corelib
from elevsim.carmodel import MODE_OUT, CarSnapshot, CarStatic
from elevsim.contract import Request, format_ms


@dataclass(frozen=True)
class Decision:
    car_idx: int
    source: str = "local"
    candidates: list[dict[str, Any]] = field(default_factory=list)
    capacity_relaxed: bool = False


class Allocator(Protocol):
    name: str

    def allocate(
        self, request: Request, snapshots: Sequence[CarSnapshot], now_ms: int
    ) -> Decision: ...


class RoundRobin:
    """FCFS baseline: the next eligible car after the previous choice (ADR-0005)."""

    name = "round_robin"

    def __init__(self, cars: Sequence[CarStatic]) -> None:
        self._cars = list(cars)
        self._last = -1

    def allocate(self, request: Request, snapshots: Sequence[CarSnapshot], now_ms: int) -> Decision:
        m = len(self._cars)
        serving = []
        for k in range(1, m + 1):
            i = (self._last + k) % m
            if self._cars[i].serves_both(request.src, request.dst):
                if snapshots[i].mode != MODE_OUT:
                    self._last = i
                    return Decision(i)
                serving.append(i)
        if serving:  # every serving car is out of service: the one back first (ADR-0010)
            return Decision(min(serving, key=lambda i: (snapshots[i].t_ms, i)))
        raise ValueError(f"no elevator serves both {request.src} and {request.dst}")


def allocate_msg(
    request: Request, snapshots: Sequence[CarSnapshot], now_ms: int, strategy: str, seq: int
) -> dict[str, Any]:
    """The protocol `allocate` message (ADR-0011): the same bytes the board receives."""
    return {
        "v": 1,
        "type": "allocate",
        "seq": seq,
        "config_id": "local",
        "now_ms": now_ms,
        "strategy": strategy,
        "request": {
            "request_id": request.request_id,
            "time_s": float(format_ms(request.time_ms)),
            "src": request.src,
            "dst": request.dst,
        },
        "cars": [s.to_list() for s in snapshots],
    }


class LocalAllocator:
    """A core strategy run in process through the same protocol handler the board runs."""

    def __init__(self, strategy: str, cars: Sequence[CarStatic]) -> None:
        self.name = strategy
        self._cars = list(cars)
        self._session = corelib.load().session()
        self._seq = 0
        reply = self._session.handle(
            {
                "v": 1,
                "type": "configure",
                "seq": 0,
                "config_id": "local",
                "cars": [c.to_config() for c in self._cars],
            }
        )
        if reply["type"] != "configure_ok":
            raise ValueError(f"core rejected the cars: {reply}")

    def allocate(self, request: Request, snapshots: Sequence[CarSnapshot], now_ms: int) -> Decision:
        self._seq += 1
        msg = allocate_msg(request, snapshots, now_ms, self.name, self._seq)
        msg["explain"] = True
        reply = self._session.handle(msg)
        if reply["type"] != "allocation":
            raise ValueError(f"core could not allocate {request.request_id}: {reply}")
        chosen = reply["response"]["elevator_id"]
        idx = next(i for i, c in enumerate(self._cars) if c.eid == chosen)
        return Decision(idx, "local", reply["candidates"], reply["capacity_relaxed"])


CORE_STRATEGIES = ("marginal_cost", "selfish", "no_capacity_filter", "look_eta", "nearest_car")
STRATEGIES = (*CORE_STRATEGIES, "round_robin")


def make_allocator(name: str, cars: Sequence[CarStatic]) -> Allocator:
    if name == "round_robin":
        return RoundRobin(cars)
    if name in CORE_STRATEGIES:
        return LocalAllocator(name, cars)
    raise ValueError(f"unknown strategy {name!r}; available: {', '.join(STRATEGIES)}")
