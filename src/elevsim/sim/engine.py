"""Discrete-event simulator on an integer-ms clock (ADR-0002).

v0 (walking skeleton): each car serves one passenger at a time in FIFO order, using the C++
core's `next_stop_fifo` through `elevsim.corelib`. Card C4 replaces this with the full car state
machine of DESIGN.md section 4.
"""

from __future__ import annotations

import heapq
import random
from collections.abc import Sequence
from dataclasses import dataclass, field

from elevsim import corelib
from elevsim.alloc import Allocator
from elevsim.carmodel import MODE_IDLE, MODE_MOVING, MODE_OPEN, CarSnapshot, CarStatic
from elevsim.contract import ElevatorSpec, OutputRow, Request, SimulationConfig
from elevsim.motion import car_static, round_half_up_ms

# Event phases at equal timestamps (ADR-0009): car events before calls.
PHASE_CAR = 1
PHASE_CALL = 3

EV_CALL = 0
EV_ARRIVE = 1
EV_DOORS_OPENED = 2
EV_DWELL_DONE = 3
EV_DOORS_CLOSED = 4


@dataclass
class Passenger:
    request: Request
    order: int
    z: float


@dataclass
class Car:
    static: CarStatic
    spec: ElevatorSpec
    floor: int
    mode: int = MODE_IDLE
    direction: int = 0
    t_ms: int = 0
    target: int = 0
    waiting: list[Passenger] = field(default_factory=list)
    onboard: list[Passenger] = field(default_factory=list)

    def board_ms(self, p: Passenger) -> int:
        """One passenger's boarding (and leaving) time on this car (ADR-0009)."""
        s = self.spec
        return max(s.board_min_ms, round_half_up_ms(s.board_mean_s + s.board_std_s * p.z))

    def snapshot(self) -> CarSnapshot:
        return CarSnapshot(
            self.mode,
            self.floor,
            self.direction,
            self.t_ms,
            self.target,
            0,
            [[p.request.src, p.request.dst] for p in self.waiting],
            [p.request.dst for p in self.onboard],
        )


@dataclass(frozen=True)
class RunResult:
    rows: list[OutputRow]
    drained: bool
    end_reason: str
    sim_end_ms: int
    events: int
    stops: int
    delivered: int


def build_cars(config: SimulationConfig, passenger_kg: float = 75.0) -> list[CarStatic]:
    return [car_static(i, e, passenger_kg) for i, e in enumerate(config.building.elevators)]


def boarding_draws(seed: int, n: int) -> list[float]:
    """One standard normal per original request, in file order, drawn up front (ADR-0009)."""
    rng = random.Random(seed)
    return [rng.gauss(0.0, 1.0) for _ in range(n)]


class Simulator:
    def __init__(
        self, config: SimulationConfig, cars: Sequence[CarStatic], allocator: Allocator
    ) -> None:
        self.config = config
        self.allocator = allocator
        self._core = corelib.load()
        specs = config.building.elevators
        self.cars = [
            Car(static=c, spec=specs[c.idx], floor=specs[c.idx].initial_floor) for c in cars
        ]
        self._heap: list[tuple[int, int, int, int, int]] = []
        self._seq = 0
        self._rows: list[OutputRow] = []
        self._stops = 0
        self._delivered = 0

    def _push(self, t: int, phase: int, order: int, kind: int) -> None:
        heapq.heappush(self._heap, (t, phase, order, self._seq, kind))
        self._seq += 1

    def _row(self, p: Passenger, t: int, car: Car, event: str, floor: int) -> None:
        r = p.request
        self._rows.append(OutputRow(r.request_id, t, r.src, r.dst, car.spec.id, event, floor))

    def run(self, requests: Sequence[Request]) -> RunResult:
        draws = boarding_draws(self.config.seed, len(requests))
        passengers = [Passenger(r, i, draws[i]) for i, r in enumerate(requests)]
        for p in passengers:
            self._push(p.request.time_ms, PHASE_CALL, p.order, EV_CALL)
        events = 0
        t = 0
        while self._heap:
            t, _phase, order, _seq, kind = heapq.heappop(self._heap)
            events += 1
            if kind == EV_CALL:
                self._on_call(passengers[order], t)
                continue
            car = self.cars[order]
            if kind == EV_ARRIVE:
                car.floor = car.target
                car.mode = MODE_OPEN
                self._push(t + car.spec.door_open_ms, PHASE_CAR, order, EV_DOORS_OPENED)
            elif kind == EV_DOORS_OPENED:
                self._on_doors_opened(car, t)
            elif kind == EV_DWELL_DONE:
                self._push(t + car.spec.door_close_ms, PHASE_CAR, order, EV_DOORS_CLOSED)
            else:  # EV_DOORS_CLOSED
                car.mode = MODE_IDLE
                self._start_next(car, t)
        return RunResult(
            rows=self._rows,
            drained=self._delivered == len(passengers),
            end_reason="all_delivered",
            sim_end_ms=t,
            events=events,
            stops=self._stops,
            delivered=self._delivered,
        )

    def _on_call(self, p: Passenger, t: int) -> None:
        snaps = [c.snapshot() for c in self.cars]
        decision = self.allocator.allocate(p.request, snaps, t)
        car = self.cars[decision.car_idx]
        if not car.static.serves_both(p.request.src, p.request.dst):
            raise RuntimeError(f"{self.allocator.name} chose {car.spec.id} for {p.request}")
        self._row(p, t, car, "ASSIGN", p.request.src)
        car.waiting.append(p)
        if car.mode == MODE_IDLE:
            self._start_next(car, t)

    def _start_next(self, car: Car, t: int) -> None:
        target = self._core.next_stop_fifo(
            [p.request.dst for p in car.onboard], [p.request.src for p in car.waiting]
        )
        if target is None:
            car.mode = MODE_IDLE
            car.direction = 0
            return
        car.target = target
        if target == car.floor:
            car.mode = MODE_OPEN
            self._push(t + car.spec.door_open_ms, PHASE_CAR, car.static.idx, EV_DOORS_OPENED)
            return
        car.mode = MODE_MOVING
        car.direction = 1 if target > car.floor else -1
        car.t_ms = t
        travel = car.static.travel_ms[abs(target - car.floor)]
        self._push(t + travel, PHASE_CAR, car.static.idx, EV_ARRIVE)

    def _on_doors_opened(self, car: Car, t: int) -> None:
        self._stops += 1
        dwell = 0
        for p in [p for p in car.onboard if p.request.dst == car.floor]:
            self._row(p, t, car, "DROPOFF", car.floor)
            car.onboard.remove(p)
            self._delivered += 1
            dwell += car.board_ms(p)
        if not car.onboard and car.waiting and car.waiting[0].request.src == car.floor:
            p = car.waiting.pop(0)
            self._row(p, t, car, "PICKUP", car.floor)
            car.onboard.append(p)
            dwell += car.board_ms(p)
        self._push(t + dwell, PHASE_CAR, car.static.idx, EV_DWELL_DONE)
