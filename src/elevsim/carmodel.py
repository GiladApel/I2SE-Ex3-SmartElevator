"""Python-side car data shapes (DESIGN.md section 3). Data only: the algorithm lives in C++."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

MODE_IDLE = 0
MODE_MOVING = 1
MODE_OPEN = 2
MODE_CLOSING = 3
MODE_OUT = 4


@dataclass(frozen=True)
class CarStatic:
    """Static car description, as sent to the core in `configure`."""

    idx: int
    eid: str
    floors: list[int]
    capacity: int
    door_open_ms: int
    door_close_ms: int
    board_mean_ms: int
    travel_ms: list[int]
    brake_ms: list[int]

    def serves(self, floor: int) -> bool:
        return floor in self.floors

    def serves_both(self, src: int, dst: int) -> bool:
        return self.serves(src) and self.serves(dst)

    def to_config(self) -> dict[str, Any]:
        return {
            "id": self.eid,
            "floors": self.floors,
            "capacity": self.capacity,
            "door_open_ms": self.door_open_ms,
            "door_close_ms": self.door_close_ms,
            "board_mean_ms": self.board_mean_ms,
            "travel_ms": self.travel_ms,
            "brake_ms": self.brake_ms,
        }


@dataclass(frozen=True)
class CarSnapshot:
    """Dynamic car state seen by an allocator; no drawn random values (ADR-0009)."""

    mode: int
    floor: int
    direction: int
    t_ms: int
    target: int
    aux_ms: int
    waiting: list[list[int]] = field(default_factory=list)
    onboard: list[int] = field(default_factory=list)

    def to_list(self) -> list[Any]:
        return [
            self.mode,
            self.floor,
            self.direction,
            self.t_ms,
            self.target,
            self.aux_ms,
            [[p[0], p[1]] for p in self.waiting],
            list(self.onboard),
        ]
