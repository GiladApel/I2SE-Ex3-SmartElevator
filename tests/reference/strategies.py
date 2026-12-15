"""Reference car choice (ALGORITHM.md sections 2 and 4, ADR-0005, ADR-0010): a literal
transcription that must match core/src/strategies.cpp."""

from __future__ import annotations

from dataclasses import dataclass, field

from tests.reference.model import MODE_OUT, CarSnapshot, CarStatic
from tests.reference.route import plan


@dataclass
class Decision:
    car_idx: int
    costs: list[int | None]
    candidates: list[dict[str, object]] = field(default_factory=list)
    capacity_relaxed: bool = False


RULES = {
    # name: (route_based, count_others, capacity_filter, pickup_only)
    "marginal_cost": (True, True, True, False),
    "selfish": (True, False, True, False),
    "no_capacity_filter": (True, True, False, False),
    "look_eta": (True, True, False, True),
    "nearest_car": (False, False, False, False),
}


def eligible(car: CarStatic, snap: CarSnapshot, src: int, dst: int) -> bool:
    return car.serves_both(src, dst) and snap.mode != MODE_OUT


def allocate(
    name: str, cars: list[CarStatic], snaps: list[CarSnapshot], src: int, dst: int, now_ms: int
) -> Decision:
    if name not in RULES:
        raise ValueError(f"unknown strategy {name}")
    route_based, count_others, capacity_filter, pickup_only = RULES[name]
    costs: list[int | None] = [None] * len(cars)
    rows: list[dict[str, object]] = []
    ok: list[tuple[int, int, int]] = []
    relaxed: list[tuple[int, int, int]] = []
    out_of_service: list[tuple[int, int]] = []
    for i, (car, snap) in enumerate(zip(cars, snaps, strict=True)):
        row: dict[str, object] = {"elevator_id": car.eid, "eligible": False}
        rows.append(row)
        if not car.serves_both(src, dst):
            row["filtered_reason"] = "does_not_serve"
            continue
        if snap.mode == MODE_OUT:
            row["filtered_reason"] = "out_of_service"
            out_of_service.append((snap.t_ms, i))
            continue
        over = False
        pickup = 0
        if route_based:
            base = plan(car, snap, now_ms, None)
            with_ = plan(car, snap, now_ms, [src, dst])
            me = len(with_.pickup_ms) - 1
            pickup, drop = with_.pickup_ms[me], with_.drop_ms[me]
            own = drop - now_ms
            delay = sum(with_.drop_ms[k] - base.drop_ms[k] for k in range(me))
            cost = pickup - now_ms if pickup_only else own + (delay if count_others else 0)
            loads = [s[6] for s in with_.stops[with_.pickup_stop[me] : with_.drop_stop[me]]]
            over = any(load > car.capacity for load in loads)
            row.update(
                pickup_eta_ms=pickup, dropoff_eta_ms=drop, own_time_ms=own, delay_others_ms=delay
            )
        else:
            cost = car.travel_ms[abs(snap.floor - src)]
        row["cost_ms"] = cost
        costs[i] = cost
        if capacity_filter and over:
            row["filtered_reason"] = "capacity"
            relaxed.append((cost, pickup, i))
            continue
        row["eligible"] = True
        ok.append((cost, pickup, i))
    if ok and relaxed:
        full = cars[min(relaxed)[2]]
        stop_ms = full.door_open_ms + full.door_close_ms + full.board_mean_ms
        if min(ok)[0] > min(relaxed)[0] + stop_ms:
            ok = []
    if ok:
        return Decision(min(ok)[2], costs, rows)
    if relaxed:
        return Decision(min(relaxed)[2], costs, rows, capacity_relaxed=True)
    if out_of_service:
        return Decision(min(out_of_service)[1], costs, rows)
    raise ValueError("no eligible car")
