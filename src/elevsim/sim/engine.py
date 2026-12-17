"""Discrete-event simulator on an integer-ms clock (ADR-0002, DESIGN.md section 4).

Every routing decision comes from the C++ core's route plan (ADR-0004): where a car goes next,
whether a moving car retargets, and who boards at a stop. The engine only executes those plans
with the actual (drawn) boarding times, so predicted order equals actual order.
"""

from __future__ import annotations

import heapq
import random
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from elevsim import corelib
from elevsim.alloc import Allocator
from elevsim.carmodel import (
    MODE_CLOSING,
    MODE_IDLE,
    MODE_MOVING,
    MODE_OPEN,
    MODE_OUT,
    CarSnapshot,
    CarStatic,
)
from elevsim.contract import ElevatorSpec, OutputRow, Request, SimulationConfig
from elevsim.motion import car_static, round_half_up_ms

# Event phases at equal timestamps (ADR-0009): outage end, car events, outage start, calls.
PHASE_OUTAGE_END = 0
PHASE_CAR = 1
PHASE_OUTAGE_START = 2
PHASE_CALL = 3

EV_CALL = 0
EV_ARRIVE = 1
EV_DOORS_OPENED = 2
EV_DWELL_DONE = 3
EV_DOORS_CLOSED = 4
EV_OUTAGE_START = 5
EV_OUTAGE_END = 6


@dataclass(frozen=True)
class Limits:
    """Guards that end a run instead of letting it spin (ADR-0008)."""

    max_retries_per_passenger: int = 20
    drain_horizon_ms: int = 7_200_000
    max_events_same_time: int = 100_000


@dataclass(frozen=True)
class Outage:
    """A car out of service from start to end (run config only, never the contract)."""

    car_idx: int
    start_ms: int
    end_ms: int


@dataclass
class Passenger:
    request: Request  # the current request; replaced by a retry after a bounce
    z: float  # boarding draw, inherited by retries (ADR-0009)
    retries: int = 0


@dataclass
class Car:
    static: CarStatic
    spec: ElevatorSpec
    config: dict[str, Any]
    floor: int  # current floor; while moving, the floor it departed from
    mode: int = MODE_IDLE
    direction: int = 0
    t_ms: int = 0  # departure time while moving
    target: int = 0
    aux_ms: int = 0  # doors-open time while at a stop
    dwell_end_ms: int = 0  # actual end of boarding/alighting at the current stop
    closed_at_ms: int = 0
    stop_count: int = 0  # passengers handled at the current stop (for the honest estimate)
    gen: int = 0  # invalidates scheduled events after a retarget or a longer dwell
    out_until_ms: int = -1  # end of the current outage, -1 when in service
    evacuating: bool = False  # outage started; riders still to be let out (ADR-0010)
    planner: corelib.CarPlanner | None = None
    queue: list[int] = field(default_factory=list)
    waiting: list[Passenger] = field(default_factory=list)
    onboard: list[Passenger] = field(default_factory=list)

    def board_ms(self, p: Passenger) -> int:
        """One passenger's boarding (and leaving) time on this car (ADR-0009)."""
        s = self.spec
        return max(s.board_min_ms, round_half_up_ms(s.board_mean_s + s.board_std_s * p.z))

    @property
    def out_of_service(self) -> bool:
        return self.out_until_ms >= 0

    def snapshot(self, mode: int | None = None, public: bool = False) -> CarSnapshot:
        """What an allocator may know: positions, plans and mean-based estimates only.

        `public` snapshots show an out-of-service car as OUT (resuming at its outage end).
        """
        if public and self.out_of_service:
            return CarSnapshot(
                MODE_OUT, self.floor, 0, self.out_until_ms, self.floor, 0,
                [[p.request.src, p.request.dst] for p in self.waiting],
                [p.request.dst for p in self.onboard],
            )  # fmt: skip
        mode = self.mode if mode is None else mode
        t_ms, target, aux = 0, self.floor, 0
        if mode == MODE_MOVING:
            t_ms, target = self.t_ms, self.target
        elif mode == MODE_OPEN:
            aux = self.aux_ms
            t_ms = self.aux_ms + self.stop_count * self.static.board_mean_ms
        elif mode == MODE_CLOSING:
            t_ms = self.closed_at_ms
        return CarSnapshot(
            mode,
            self.floor,
            self.direction,
            t_ms,
            target,
            aux,
            [[p.request.src, p.request.dst] for p in self.waiting],
            [p.request.dst for p in self.onboard],
        )


@dataclass(frozen=True)
class RunResult:
    rows: list[OutputRow]
    trace: list[dict[str, Any]]
    drained: bool
    end_reason: str
    sim_end_ms: int
    events: int
    stops: int
    delivered: int
    bounces: int
    retries: int
    passengers: int
    evacuations: int = 0


def build_cars(config: SimulationConfig, passenger_kg: float = 75.0) -> list[CarStatic]:
    return [car_static(i, e, passenger_kg) for i, e in enumerate(config.building.elevators)]


def boarding_draws(seed: int, n: int) -> list[float]:
    """One standard normal per original request, in file order, drawn up front (ADR-0009)."""
    rng = random.Random(seed)
    return [rng.gauss(0.0, 1.0) for _ in range(n)]  # pragma: no mutate (1.0 is gauss's default)


def retry_id(original: str, k: int) -> str:
    return f"{original}-retry{k}"


class GuardError(Exception):
    """A guard of ADR-0008 fired; the run ends with drained = false."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Simulator:
    def __init__(
        self,
        config: SimulationConfig,
        cars: Sequence[CarStatic],
        allocator: Allocator,
        passenger_kg: float = 75.0,
        limits: Limits | None = None,
        outages: Sequence[Outage] = (),
    ) -> None:
        self.config = config
        self.allocator = allocator
        self.passenger_kg = passenger_kg
        self.limits = limits or Limits()
        self._core = corelib.load()
        specs = config.building.elevators
        self.cars = [
            Car(static=c, spec=specs[c.idx], config=c.to_config(), floor=specs[c.idx].initial_floor)
            for c in cars
        ]
        for car in self.cars:
            car.planner = self._core.car_planner(car.config)
        self._heap: list[tuple[int, int, int, int, int, int]] = []
        self._seq = 0  # pragma: no mutate (see _push)
        self._rows: list[OutputRow] = []
        self._trace: list[dict[str, Any]] = []
        self._calls: list[Passenger] = []
        self._stops = 0
        self._delivered = 0
        self._bounces = 0
        self._evacuations = 0
        self._outages = list(outages)

    # --- events -----------------------------------------------------------------------------

    def _push(self, t: int, phase: int, order: int, kind: int, gen: int = 0) -> None:
        heapq.heappush(self._heap, (t, phase, order, self._seq, kind, gen))
        # Never decides: (t, phase, order) already differ, or gen cancels the older car event.
        self._seq += 1  # pragma: no mutate

    def _schedule(self, car: Car, t: int, kind: int) -> None:
        car.gen += 1  # pragma: no mutate (only equality with the newest gen is ever tested)
        self._push(t, PHASE_CAR, car.static.idx, kind, car.gen)

    def _call(self, p: Passenger, t: int) -> None:
        self._calls.append(p)
        self._push(t, PHASE_CALL, len(self._calls) - 1, EV_CALL)

    def run(self, requests: Sequence[Request]) -> RunResult:
        draws = boarding_draws(self.config.seed, len(requests))
        for i, r in enumerate(requests):
            self._call(Passenger(r, draws[i]), r.time_ms)
        for k, o in enumerate(self._outages):
            self._push(o.start_ms, PHASE_OUTAGE_START, o.car_idx, EV_OUTAGE_START, k)
            self._push(o.end_ms, PHASE_OUTAGE_END, o.car_idx, EV_OUTAGE_END)
        last_call = max((r.time_ms for r in requests), default=0)
        events, t, same_t, reason = 0, 0, 0, "all_delivered"
        try:
            while self._heap:
                t_next, _phase, order, _seq, kind, gen = heapq.heappop(self._heap)
                same_t = same_t + 1 if t_next == t else 1
                t = t_next
                if same_t > self.limits.max_events_same_time:
                    raise GuardError("event_cap")
                if t > last_call + self.limits.drain_horizon_ms:
                    raise GuardError("drain_horizon")
                if kind == EV_CALL:
                    events += 1
                    self._on_call(self._calls[order], t)
                    continue
                car = self.cars[order]
                if kind == EV_OUTAGE_START:
                    events += 1
                    self._on_outage_start(car, self._outages[gen], t)
                    continue
                if kind == EV_OUTAGE_END:
                    events += 1
                    self._on_outage_end(car, t)
                    continue
                if gen != car.gen:
                    continue  # cancelled by a retarget or a longer dwell
                events += 1
                if kind == EV_ARRIVE:
                    self._on_arrive(car, t)
                elif kind == EV_DOORS_OPENED:
                    self._on_doors_opened(car, t)
                elif kind == EV_DWELL_DONE:
                    car.mode = MODE_CLOSING
                    car.closed_at_ms = t + car.spec.door_close_ms
                    self._car_event(car, t, "dwell_done")
                    # The dispatch's else takes any other kind, so the value is not tested.
                    self._schedule(car, car.closed_at_ms, EV_DOORS_CLOSED)  # pragma: no mutate
                else:  # EV_DOORS_CLOSED, the only kind left
                    self._car_event(car, t, "doors_closed")
                    self._go(car, t)
        except GuardError as g:
            reason = g.reason
        drained = reason == "all_delivered" and self._delivered == len(requests)
        self._trace.append({"type": "run_end", "t_ms": t, "drained": drained, "reason": reason})
        return RunResult(
            rows=self._rows,
            trace=self._trace,
            drained=drained,
            end_reason=reason,
            sim_end_ms=t,
            events=events,
            stops=self._stops,
            delivered=self._delivered,
            bounces=self._bounces,
            retries=len(self._calls) - len(requests),
            passengers=len(requests),
            evacuations=self._evacuations,
        )

    # --- planning ---------------------------------------------------------------------------

    def _plan(self, car: Car, snap: CarSnapshot, now: int) -> dict[str, Any]:
        assert car.planner is not None
        plan = car.planner.plan(snap.to_list(), now)
        if plan["status"] != "ok":
            raise RuntimeError(f"core could not plan car {car.spec.id}: {plan['status']}")
        car.queue = [s[0] for s in plan["stops"]]
        return plan

    def _go(self, car: Car, t: int) -> None:
        """Doors closed at car.floor: reopen here, depart, or go idle, as the plan says."""
        if car.evacuating:
            if car.onboard:
                self._open(car, t + car.spec.door_open_ms)  # reopen to let riders out
            else:
                self._enter_out(car, t)
            return
        if car.mode == MODE_OUT:
            return
        plan = self._plan(car, car.snapshot(MODE_IDLE), t)
        if not plan["stops"]:
            car.mode, car.direction = MODE_IDLE, 0
            self._car_event(car, t, "idle")
            return
        first = plan["stops"][0][0]
        if first == car.floor:
            self._open(car, t + car.spec.door_open_ms)
            return
        car.mode, car.t_ms, car.target = MODE_MOVING, t, first
        car.direction = 1 if first > car.floor else -1  # pragma: no mutate (first != floor here)
        self._car_event(car, t, "depart", to_floor=first)
        self._schedule(car, t + car.static.travel_ms[abs(first - car.floor)], EV_ARRIVE)

    def _open(self, car: Car, opened_at: int) -> None:
        car.mode, car.aux_ms, car.stop_count = MODE_OPEN, opened_at, 0
        self._schedule(car, opened_at, EV_DOORS_OPENED)

    # --- handlers ---------------------------------------------------------------------------

    def _on_call(self, p: Passenger, t: int) -> None:
        req = p.request
        decision = self.allocator.allocate(req, [c.snapshot(public=True) for c in self.cars], t)
        car = self.cars[decision.car_idx]
        if not car.static.serves_both(req.src, req.dst):
            raise RuntimeError(f"{self.allocator.name} chose {car.spec.id} for {req}")
        self._row(p, t, car, "ASSIGN", req.src)
        self._trace += decision.link
        record: dict[str, Any] = {
            "type": "decision",
            "t_ms": t,
            "request_id": req.request_id,
            "strategy": self.allocator.name,
            "source": decision.source,
        }
        if decision.fallback_reason is not None:
            record["fallback_reason"] = decision.fallback_reason
        if decision.remote_choice is not None:
            record["remote_choice"] = decision.remote_choice
        self._trace.append(
            record
            | {
                "chosen": car.spec.id,
                "capacity_relaxed": decision.capacity_relaxed,
                "candidates": decision.candidates,
            }
        )
        car.waiting.append(p)
        if car.out_of_service:
            return  # ADR-0010 fallback: served after the outage
        if car.mode == MODE_IDLE:
            self._go(car, t)
        elif car.mode == MODE_MOVING:
            plan = self._plan(car, car.snapshot(), t)
            first = plan["stops"][0][0]
            if first != car.target:
                car.target = first
                self._car_event(car, t, "retarget", to_floor=first)
                arrive = car.t_ms + car.static.travel_ms[abs(first - car.floor)]
                self._schedule(car, arrive, EV_ARRIVE)
        elif car.mode == MODE_OPEN and t >= car.aux_ms:
            self._board_late(car, p, t)

    def _board_late(self, car: Car, p: Passenger, t: int) -> None:
        """Doors already open on p's floor: board now if the plan says so and there is room."""
        plan = self._plan(car, car.snapshot(), t)
        idx = len(car.onboard) + car.waiting.index(p)
        if plan["pickup_stop"][idx] != 0 or len(car.onboard) >= car.static.capacity:
            return
        car.waiting.remove(p)
        car.onboard.append(p)
        self._row(p, t, car, "PICKUP", car.floor)
        car.stop_count += 1
        car.dwell_end_ms = max(car.dwell_end_ms, t) + car.board_ms(p)
        self._schedule(car, car.dwell_end_ms, EV_DWELL_DONE)

    def _on_arrive(self, car: Car, t: int) -> None:
        car.floor = car.target
        self._car_event(car, t, "arrive")
        self._open(car, t + car.spec.door_open_ms)

    def _on_doors_opened(self, car: Car, t: int) -> None:
        self._stops += 1
        dwell = 0
        for p in [p for p in car.onboard if p.request.dst == car.floor]:
            car.onboard.remove(p)
            self._row(p, t, car, "DROPOFF", car.floor)
            self._delivered += 1
            car.stop_count += 1
            dwell += car.board_ms(p)
        if car.evacuating:
            dwell += self._evacuate(car, t)
            car.dwell_end_ms = t + dwell
            self._car_event(car, t, "doors_opened")
            self._schedule(car, car.dwell_end_ms, EV_DWELL_DONE)
            return
        plan = self._plan(car, car.snapshot(), t)
        first = plan["stops"][0] if plan["stops"] else None
        n_on = len(car.onboard)
        boarders = [p for i, p in enumerate(car.waiting) if plan["pickup_stop"][n_on + i] == 0]
        for p in boarders:
            car.waiting.remove(p)
            if len(car.onboard) < car.static.capacity:
                car.onboard.append(p)
                self._row(p, t, car, "PICKUP", car.floor)
                car.stop_count += 1
                dwell += car.board_ms(p)
            else:
                self._bounce(car, p, t)
        if first is not None and first[0] == car.floor and first[7] != 0:
            car.direction = first[7]
        elif not car.onboard and not car.waiting:
            car.direction = 0
        car.dwell_end_ms = t + dwell
        self._car_event(car, t, "doors_opened")
        self._schedule(car, car.dwell_end_ms, EV_DWELL_DONE)

    def _bounce(self, car: Car, p: Passenger, t: int) -> None:
        """The car arrived full: the passenger calls again with a new id (ADR-0008)."""
        self._bounces += 1
        self._retry(car, p, t, car.floor, "full")

    def _retry(self, car: Car, p: Passenger, t: int, src: int, reason: str) -> None:
        p.retries += 1
        if p.retries > self.limits.max_retries_per_passenger:
            raise GuardError("retry_limit")
        original = p.request.request_id.split("-retry")[0]
        new = Request(retry_id(original, p.retries), t, src, p.request.dst)
        self._trace.append(
            {
                "type": "bounce",
                "t_ms": t,
                "request_id": p.request.request_id,
                "elevator_id": car.spec.id,
                "floor": src,
                "reason": reason,
                "retry_request_id": new.request_id,
            }
        )
        p.request = new
        self._call(p, t)

    # --- outages (ADR-0010) -----------------------------------------------------------------

    def _on_outage_start(self, car: Car, outage: Outage, t: int) -> None:
        car.out_until_ms = outage.end_ms
        self._car_event(car, t, "out_of_service")
        for p in list(car.waiting):
            car.waiting.remove(p)
            self._retry(car, p, t, p.request.src, "outage_waiting")
        if car.mode == MODE_IDLE:
            self._enter_out(car, t)  # pragma: no mutate (t is unused: the car is out)
            return
        car.evacuating = True
        if car.mode == MODE_OPEN and t >= car.aux_ms:
            car.dwell_end_ms = max(car.dwell_end_ms, t) + self._evacuate(car, t)
            self._schedule(car, car.dwell_end_ms, EV_DWELL_DONE)
        # MOVING: finish the committed segment, then evacuate at the doors-open event.
        # CLOSING: _go reopens to evacuate once the doors are closed.

    def _evacuate(self, car: Car, t: int) -> int:
        """Riders get out here and call again from this floor; returns the time it takes."""
        dwell = 0
        for p in list(car.onboard):
            car.onboard.remove(p)
            self._evacuations += 1
            dwell += car.board_ms(p)
            self._retry(car, p, t, car.floor, "outage_evacuated")
        return dwell

    def _enter_out(self, car: Car, t: int) -> None:
        car.evacuating = False  # pragma: no mutate (None is as falsy)
        if not car.out_of_service:  # the outage already ended during the evacuation
            self._go(car, t)
            return
        car.mode, car.direction = MODE_OUT, 0
        car.gen += 1  # pragma: no mutate (only equality with the newest gen is ever tested)

    def _on_outage_end(self, car: Car, t: int) -> None:
        car.out_until_ms = -1  # pragma: no mutate (any negative value means in service)
        self._car_event(car, t, "in_service")
        if car.mode == MODE_OUT:
            car.mode = MODE_IDLE
            self._go(car, t)

    # --- records ----------------------------------------------------------------------------

    def _row(self, p: Passenger, t: int, car: Car, event: str, floor: int) -> None:
        r = p.request
        self._rows.append(OutputRow(r.request_id, t, r.src, r.dst, car.spec.id, event, floor))

    def _car_event(self, car: Car, t: int, event: str, to_floor: int | None = None) -> None:
        persons = len(car.onboard)
        record: dict[str, Any] = {
            "type": "car_event",
            "t_ms": t,
            "elevator_id": car.spec.id,
            "event": event,
            "state": {
                "elevator_id": car.spec.id,
                "time_s": t / 1000,
                "floor": car.floor,  # last floor passed (contract ElevatorState)
                "queue": list(car.queue),
                "persons": persons,
                "load_kg": persons * self.passenger_kg,
            },
        }
        if car.mode == MODE_MOVING:  # set before depart and retarget are recorded
            record["from_floor"] = car.floor
            record["depart_ms"] = car.t_ms
        if to_floor is not None:
            record["to_floor"] = to_floor
        self._trace.append(record)
