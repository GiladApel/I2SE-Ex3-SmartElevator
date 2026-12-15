"""Trapezoid motion model -> integer-ms tables for the core (ADR-0002, ADR-0004).

The only place where motion is computed in floats. Model [CONTRACT]: constant acceleration to
max speed, cruise, constant deceleration equal to the acceleration.
"""

from __future__ import annotations

import math

from elevsim.carmodel import CarStatic
from elevsim.contract import ElevatorSpec


def round_half_up_ms(seconds: float) -> int:
    return math.floor(seconds * 1000 + 0.5)


def travel_s(d: int, v: float, a: float) -> float:
    """Rest-to-rest travel time over d floors: triangle below v^2/a, trapezoid above."""
    if d == 0:
        return 0.0
    if d >= v * v / a:
        return d / v + v / a
    return 2.0 * math.sqrt(d / a)


def build_tables(spec: ElevatorSpec) -> tuple[list[int], list[int]]:
    """travel_ms[d] and brake_ms[d] for d = 0..span of the car's floors.

    brake_ms[d] is the time after departure at which braking for a stop d floors away starts;
    two trips from rest have identical profiles until the shorter one starts braking.
    """
    span = max(spec.floors) - min(spec.floors)
    v, a = spec.max_speed, spec.accel
    travel = [round_half_up_ms(travel_s(d, v, a)) for d in range(span + 1)]
    brake = [0] + [
        travel[d] - round_half_up_ms(min(v, math.sqrt(a * d)) / a) for d in range(1, span + 1)
    ]
    return travel, brake


def effective_capacity(spec: ElevatorSpec, passenger_kg: float = 75.0) -> int:
    """min(max_persons, floor(max_weight_kg / passenger_kg)) (ADR-0007)."""
    return max(0, min(spec.max_persons, math.floor(spec.max_weight_kg / passenger_kg)))


def board_mean_ms(spec: ElevatorSpec) -> int:
    return round_half_up_ms(spec.board_mean_s)


def car_static(idx: int, spec: ElevatorSpec, passenger_kg: float = 75.0) -> CarStatic:
    travel, brake = build_tables(spec)
    return CarStatic(
        idx,
        spec.id,
        list(spec.floors),
        effective_capacity(spec, passenger_kg),
        spec.door_open_ms,
        spec.door_close_ms,
        board_mean_ms(spec),
        travel,
        brake,
    )
