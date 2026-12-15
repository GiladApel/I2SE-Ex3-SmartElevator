"""Reference stop ordering and time prediction: a literal transcription of ALGORITHM.md section 3
and ADR-0004. Must match core/src/route.cpp exactly (differential tests)."""

from __future__ import annotations

from dataclasses import dataclass, field

from tests.reference.model import (
    MODE_CLOSING,
    MODE_MOVING,
    MODE_OPEN,
    MODE_OUT,
    CarSnapshot,
    CarStatic,
)

NO_STOP = -1000000
UP = 1


def next_stop_fifo(onboard: list[int], waiting: list[list[int]]) -> int:
    """v0: the rider's destination, else the first waiting passenger's source."""
    if onboard:
        return onboard[0]
    if waiting:
        return waiting[0][0]
    return NO_STOP


def sign(x: int) -> int:
    return (x > 0) - (x < 0)


def ahead(f: int, pos: int, d: int, inclusive: bool) -> bool:
    delta = d * (f - pos)
    return delta >= 0 if inclusive else delta > 0


@dataclass
class Pax:
    src: int
    dst: int
    onboard: bool
    done: bool = False

    @property
    def dir(self) -> int:
        return sign(self.dst - self.src)


@dataclass
class Plan:
    # stops: [floor, arrive, open, depart, alight, board, load_after, dir_after]
    stops: list[list[int]] = field(default_factory=list)
    pickup_ms: list[int] = field(default_factory=list)
    drop_ms: list[int] = field(default_factory=list)
    pickup_stop: list[int] = field(default_factory=list)
    drop_stop: list[int] = field(default_factory=list)


class BadInputError(ValueError):
    pass


def can_stop(car: CarStatic, a: int, t0: int, target: int, f: int, now: int) -> bool:
    d = min(abs(target - a), abs(f - a))
    if d <= 0 or d >= len(car.brake_ms):
        return False
    return now <= t0 + car.brake_ms[d]


def plan(car: CarStatic, snap: CarSnapshot, now: int, extra: list[int] | None) -> Plan:
    pax = [Pax(snap.floor, d, True) for d in snap.onboard]
    pax += [Pax(s, d, False) for s, d in snap.waiting]
    if extra is not None:
        pax.append(Pax(extra[0], extra[1], False))
    n = len(pax)
    out = Plan([], [-1] * n, [-1] * n, [-1] * n, [-1] * n)
    for p in pax:
        if (not p.onboard and (p.src == p.dst or not car.serves(p.src))) or not car.serves(p.dst):
            raise BadInputError("passenger outside the car's floors")
    if not pax:
        return out
    load = len(snap.onboard)

    def departure_dir(s: int, d: int) -> int:
        live = [p for p in pax if not p.done]
        keep = any(
            ahead(p.dst, s, d, False)
            if p.onboard
            else ahead(p.src, s, d, False) or (p.src == s and p.dir == d)
            for p in live
        )
        return d if keep else (-d if live else 0)

    def next_stop(pos: int, d: int, inclusive: bool) -> int:
        live = [p for p in pax if not p.done]
        ahead_f = [
            (f, p) for p in live if ahead(f := (p.dst if p.onboard else p.src), pos, d, inclusive)
        ]
        if not ahead_f:
            return NO_STOP
        far = max(d * f for f, _ in ahead_f) * d
        cands = [f for f, p in ahead_f if p.onboard or p.dir == d]
        if any(not p.onboard and p.src == far and p.dir == -d for p in live):
            cands.append(far)
        return min(d * f for f in cands) * d if cands else NO_STOP

    def travel(a: int, b: int) -> int:
        dist = abs(b - a)
        if dist >= len(car.travel_ms):
            raise BadInputError("travel outside the table")
        return car.travel_ms[dist]

    def serve(s: int, arrive: int, open_ms: int, ready: int, d: int, pickup_ms: int) -> int:
        nonlocal load
        idx = len(out.stops)
        alight = board = 0
        for i, p in enumerate(pax):
            if not p.done and p.onboard and p.dst == s:
                p.done = True
                out.drop_ms[i], out.drop_stop[i] = open_ms, idx
                alight += 1
                load -= 1
        dep = departure_dir(s, d)
        if dep != 0:
            for i, p in enumerate(pax):
                if not p.done and not p.onboard and p.src == s and p.dir == dep:
                    p.onboard = True
                    out.pickup_ms[i], out.pickup_stop[i] = pickup_ms, idx
                    board += 1
                    load += 1
        depart = ready + (alight + board) * car.board_mean_ms + car.door_close_ms
        out.stops.append([s, arrive, open_ms, depart, alight, board, load, dep])
        return dep

    def initial_dir() -> int:
        for p in pax:
            if p.onboard:
                return sign(p.dst - snap.floor) or UP
        p = pax[0]
        return (sign(p.src - snap.floor) if p.src != snap.floor else p.dir) or UP

    d = snap.direction if snap.direction != 0 else initial_dir()
    pos = snap.floor
    ready = now
    inclusive = True

    def stop_at(s: int, arrive: int) -> None:
        nonlocal ready, pos, d, inclusive
        open_ms = arrive + car.door_open_ms
        dep = serve(s, arrive, open_ms, open_ms, d, open_ms)
        ready = out.stops[-1][3]
        pos, d, inclusive = s, (dep or d), False

    if snap.mode == MODE_OPEN:
        dep = serve(pos, snap.aux_ms, snap.aux_ms, max(now, snap.t_ms), d, max(now, snap.aux_ms))
        ready = out.stops[-1][3]
        d, inclusive = (dep or d), False
    elif snap.mode in (MODE_CLOSING, MODE_OUT):
        ready = max(now, snap.t_ms)
    elif snap.mode == MODE_MOVING:
        a, t0, target = snap.floor, snap.t_ms, snap.target
        if not can_stop(car, a, t0, target, target, now):
            first = target
        else:
            cand = next_stop(a, d, False)
            while cand != NO_STOP and not can_stop(car, a, t0, target, cand, now):
                cand = next_stop(cand, d, False)
            if cand == NO_STOP:
                reachable = [
                    f
                    for f in car.floors
                    if ahead(f, a, d, False) and can_stop(car, a, t0, target, f, now)
                ]
                cand = min(d * f for f in reachable) * d if reachable else NO_STOP
            first = cand if cand != NO_STOP else target
        stop_at(first, t0 + travel(a, first))

    guard = 4 * n + 8
    while any(not p.done for p in pax):
        if len(out.stops) > guard:
            raise BadInputError("planning did not converge")
        s = next_stop(pos, d, inclusive)
        if s == NO_STOP:
            d = -d
            s = next_stop(pos, d, inclusive)
        if s == NO_STOP:
            s = pos
        stop_at(s, ready + travel(pos, s))
    return out
