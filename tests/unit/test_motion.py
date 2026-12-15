"""Trapezoid tables checked against hand calculations (ADR-0002, ADR-0004)."""

from __future__ import annotations

import math
from itertools import pairwise

import pytest

from elevsim.contract import SimulationConfig
from elevsim.motion import build_tables, car_static, effective_capacity, travel_s


def test_contract_e1_seven_floors(example_config: SimulationConfig) -> None:
    # v=0.8, a=0.3: accelerate 8/3 s over 16/15 floors, cruise (7 - 32/15)/0.8 s, decelerate.
    e1 = example_config.building.elevators[0]
    travel, _ = build_tables(e1)
    assert travel_s(7, 0.8, 0.3) == pytest.approx(2 * 0.8 / 0.3 + (7 - 0.8**2 / 0.3) / 0.8)
    assert travel[7] == 11417


def test_triangle_and_trapezoid(example_config: SimulationConfig) -> None:
    travel, brake = build_tables(example_config.building.elevators[0])
    assert travel[:5] == [0, 3651, 5164, 6417, 7667]  # d < v^2/a = 2.133 is a triangle
    assert brake[:5] == [0, 1825, 2582, 3750, 5000]
    assert len(travel) == 23  # span of -2..20


def test_boundary_is_continuous() -> None:
    v, a = 1.0, 1.0  # boundary at d = v^2/a = 1
    assert travel_s(1, v, a) == pytest.approx(2 * math.sqrt(1 / a))
    assert travel_s(1, v, a) == pytest.approx(1 / v + v / a)


def test_hand_tables(hand_config: SimulationConfig) -> None:
    travel, brake = build_tables(hand_config.building.elevators[0])
    assert travel == [0, 2000, 3000, 4000]
    assert brake == [0, 1000, 2000, 3000]


def test_tables_are_monotone(example_config: SimulationConfig) -> None:
    for e in example_config.building.elevators:
        travel, brake = build_tables(e)
        assert all(x < y for x, y in pairwise(travel))
        assert all(x <= y for x, y in pairwise(brake))
        assert all(0 <= b < t for b, t in zip(brake[1:], travel[1:], strict=True))


def test_effective_capacity(example_config: SimulationConfig) -> None:
    e1, e2 = example_config.building.elevators
    assert effective_capacity(e1) == 13  # min(13, floor(1000/75) = 13)
    assert effective_capacity(e2) == 20  # min(20, floor(1600/75) = 21)
    assert effective_capacity(e1, passenger_kg=100) == 10


def test_car_static(example_config: SimulationConfig) -> None:
    c = car_static(1, example_config.building.elevators[1])
    assert (c.idx, c.eid, c.capacity, c.board_mean_ms) == (1, "E2", 20, 1000)
    assert c.serves(10) and not c.serves(5)
    assert c.serves_both(0, 20) and not c.serves_both(0, 5)
