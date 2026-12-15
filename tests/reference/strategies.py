"""Reference car choice (ALGORITHM.md section 2): must match core/src/strategies.cpp."""

from __future__ import annotations

from tests.reference.model import MODE_OUT, CarSnapshot, CarStatic


def eligible(car: CarStatic, snap: CarSnapshot, src: int, dst: int) -> bool:
    return car.serves_both(src, dst) and snap.mode != MODE_OUT


def nearest_car(
    cars: list[CarStatic], snaps: list[CarSnapshot], src: int, dst: int
) -> tuple[int, list[int | None]]:
    """Smallest bare travel time from the car's floor to src; ties go to config order."""
    costs: list[int | None] = [
        car.travel_ms[abs(snap.floor - src)] if eligible(car, snap, src, dst) else None
        for car, snap in zip(cars, snaps, strict=True)
    ]
    candidates = [(c, i) for i, c in enumerate(costs) if c is not None]
    if not candidates:
        raise ValueError("no eligible car")
    return min(candidates)[1], costs


def allocate(
    name: str, cars: list[CarStatic], snaps: list[CarSnapshot], src: int, dst: int, now_ms: int
) -> tuple[int, list[int | None]]:
    if name == "nearest_car":
        return nearest_car(cars, snaps, src, dst)
    raise ValueError(f"unknown strategy {name}")
