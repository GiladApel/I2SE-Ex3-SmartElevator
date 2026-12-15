"""Allocator interface (DESIGN.md section 5): the simulator cannot tell implementations apart."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from elevsim.carmodel import CarSnapshot, CarStatic
from elevsim.contract import Request


@dataclass(frozen=True)
class Decision:
    car_idx: int
    source: str = "local"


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
        for k in range(1, m + 1):
            i = (self._last + k) % m
            if self._cars[i].serves_both(request.src, request.dst):
                self._last = i
                return Decision(i)
        raise ValueError(f"no elevator serves both {request.src} and {request.dst}")


STRATEGIES = ("round_robin",)


def make_allocator(name: str, cars: Sequence[CarStatic]) -> Allocator:
    if name == "round_robin":
        return RoundRobin(cars)
    raise ValueError(f"unknown strategy {name!r}; available: {', '.join(STRATEGIES)}")
