"""Route planning: C++ core (ctypes) == Python reference on random consistent snapshots, plus the
plan properties of TESTING.md / ROADMAP C3 checked on the C++ output."""

from __future__ import annotations

from itertools import pairwise
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from elevsim import corelib
from tests.reference.model import CarStatic, snapshot_from_list
from tests.reference.route import BadInputError, plan

NOW = 10_000


@st.composite
def car_and_snapshot(draw: st.DrawFn) -> tuple[dict[str, Any], list[Any], list[int] | None]:
    top = draw(st.integers(3, 9))
    floors = sorted(draw(st.sets(st.integers(0, top), min_size=2, max_size=top + 1)))
    span = floors[-1] - floors[0]
    k = draw(st.integers(1, 3))
    travel = [0] + [k * 1000 * (d + 1) for d in range(1, span + 1)]
    board_mean = 700 * k
    car: dict[str, Any] = {
        "id": "C", "floors": floors, "capacity": 8, "door_open_ms": 1000 * k,
        "door_close_ms": 1000, "board_mean_ms": board_mean, "travel_ms": travel,
        "brake_ms": [0] + [k * 1000 * d for d in range(1, span + 1)],
    }  # fmt: skip
    pair = st.tuples(st.sampled_from(floors), st.sampled_from(floors)).filter(
        lambda p: p[0] != p[1]
    )
    waiting = [list(p) for p in draw(st.lists(pair, max_size=5))]
    mode = draw(st.sampled_from([0, 1, 2, 3, 4]))
    floor = draw(st.sampled_from(floors))
    direction, t_ms, target, aux, onboard = 0, 0, floor, 0, []
    up, down = [f for f in floors if f > floor], [f for f in floors if f < floor]
    if mode != 0 and (up or down):
        direction = draw(st.sampled_from([d for d, side in ((1, up), (-1, down)) if side]))
        side = up if direction == 1 else down
        if mode == 1:
            target = draw(st.sampled_from(side))
            t_ms = NOW - draw(st.integers(0, travel[abs(target - floor)] - 1))
            side = [f for f in side if direction * (f - target) >= 0]
        onboard = draw(st.lists(st.sampled_from(side), max_size=4))
        if mode == 2:
            aux = NOW + draw(st.integers(-3000, 500))
            t_ms = aux + draw(st.integers(0, 3)) * board_mean
        elif mode in (3, 4):
            t_ms = NOW + draw(st.integers(0, 4000))
    elif mode == 1:
        mode = 0
    snap = [mode, floor, direction, t_ms, target, aux, waiting, onboard]
    extra = draw(st.one_of(st.none(), pair.map(list)))
    return car, snap, extra


def ref_car(c: dict[str, Any]) -> CarStatic:
    return CarStatic(
        0,
        c["id"],
        c["floors"],
        c["capacity"],
        c["door_open_ms"],
        c["door_close_ms"],
        c["board_mean_ms"],
        c["travel_ms"],
        c["brake_ms"],
    )


def as_dict(p: Any) -> dict[str, Any]:
    return {
        "status": "ok", "stops": p.stops, "pickup_ms": p.pickup_ms, "drop_ms": p.drop_ms,
        "pickup_stop": p.pickup_stop, "drop_stop": p.drop_stop,
    }  # fmt: skip


@settings(max_examples=600, deadline=None)
@given(car_and_snapshot())
def test_cpp_plan_equals_reference(
    case: tuple[dict[str, Any], list[Any], list[int] | None],
) -> None:
    car, snap, extra = case
    got = corelib.load().plan(car, snap, NOW, extra)
    try:
        want = as_dict(plan(ref_car(car), snapshot_from_list(snap), NOW, extra))
    except BadInputError:
        assert got["status"] != "ok"
        return
    assert got == want


@settings(max_examples=600, deadline=None)
@given(car_and_snapshot())
def test_plan_properties(case: tuple[dict[str, Any], list[Any], list[int] | None]) -> None:
    car, snap, extra = case
    core = corelib.load()
    p = core.plan(car, snap, NOW, extra)
    if p["status"] != "ok":
        return
    stops = p["stops"]
    n_on = len(snap[7])
    pax = [(snap[1], d) for d in snap[7]] + [tuple(w) for w in snap[6]]
    if extra is not None:
        pax.append(tuple(extra))
    floors_path = [snap[1]] + [s[0] for s in stops]
    for i, (src, dst) in enumerate(pax):
        drop = p["drop_stop"][i]
        assert drop >= 0, "every passenger is delivered"
        start = 0 if i < n_on else p["pickup_stop"][i] + 1
        if i >= n_on:
            assert 0 <= p["pickup_stop"][i] < drop, "pickup before drop-off"
            assert p["pickup_ms"][i] <= p["drop_ms"][i]
        # Never ride away from the destination between boarding and alighting.
        for a, b in zip(
            floors_path[start : drop + 1], floors_path[start + 1 : drop + 2], strict=False
        ):
            assert (b - a) * (dst - src) >= 0
    for s in stops:
        assert s[0] in car["floors"]
        assert s[1] <= s[2] <= s[3]
        assert s[6] >= 0
    for s, t in pairwise(stops):
        assert s[3] <= t[1], "times never decrease"
    assert not stops or stops[-1][6] == 0


@settings(max_examples=600, deadline=None)
@given(car_and_snapshot())
def test_adding_a_passenger_never_speeds_up_others(
    case: tuple[dict[str, Any], list[Any], list[int] | None],
) -> None:
    car, snap, extra = case
    if extra is None:
        return
    core = corelib.load()
    base, more = core.plan(car, snap, NOW, None), core.plan(car, snap, NOW, extra)
    if base["status"] != "ok" or more["status"] != "ok":
        return
    for before, after in zip(base["drop_ms"], more["drop_ms"], strict=False):
        assert after >= before


def test_algorithm_section_6_numbers_through_ctypes() -> None:
    car = {
        "id": "A", "floors": [0, 1, 2, 3], "capacity": 4, "door_open_ms": 1000,
        "door_close_ms": 1000, "board_mean_ms": 1000, "travel_ms": [0, 2000, 3000, 4000],
        "brake_ms": [0, 1000, 2000, 3000],
    }  # fmt: skip
    core = corelib.load()
    in_a = core.plan(car, [1, 0, 1, 3000, 3, 0, [], [3]], 3000, [1, 2])
    assert (in_a["drop_ms"], in_a["pickup_ms"]) == ([16000, 11000], [-1, 6000])
    in_b = core.plan({**car, "id": "B"}, [0, 3, 0, 0, 3, 0, [], []], 3000, [1, 2])
    assert (in_b["drop_ms"], in_b["pickup_ms"]) == ([12000], [7000])
