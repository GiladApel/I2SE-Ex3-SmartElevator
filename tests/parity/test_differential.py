"""Differential test: random cars and snapshots through the C++ core and the Python reference."""

from __future__ import annotations

from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from elevsim import corelib
from elevsim.transport import LoopbackTransport
from tests.parity.golden import reference_answer

MAX_SPAN = 12


@st.composite
def scenario(draw: st.DrawFn) -> tuple[dict[str, Any], dict[str, Any]]:
    n_cars = draw(st.integers(1, 4))
    lo = draw(st.integers(-3, 3))
    building = list(range(lo, lo + MAX_SPAN))
    cars: list[dict[str, Any]] = []
    snaps: list[list[Any]] = []
    for i in range(n_cars):
        floors = sorted(draw(st.sets(st.sampled_from(building), min_size=2, max_size=MAX_SPAN)))
        span = floors[-1] - floors[0]
        travel = [0, *sorted(draw(st.lists(st.integers(1, 60_000), min_size=span, max_size=span)))]
        cars.append(
            {
                "id": f"E{i}",
                "floors": floors,
                "capacity": draw(st.integers(1, 20)),
                "door_open_ms": 1000,
                "door_close_ms": 1000,
                "board_mean_ms": 1000,
                "travel_ms": travel,
                "brake_ms": [t // 2 for t in travel],
            }
        )
        mode = draw(st.sampled_from([0, 1, 2, 3, 4]))
        floor = draw(st.sampled_from(floors))
        snaps.append([mode, floor, 0, 0, floor, 0, [], []])
    served = sorted({f for c in cars for f in c["floors"]})
    src = draw(st.sampled_from(served))
    dst = draw(st.sampled_from([f for f in served if f != src] or [src]))
    configure = {"v": 1, "type": "configure", "seq": 1, "config_id": "d", "cars": cars}
    allocate = {
        "v": 1,
        "type": "allocate",
        "seq": 2,
        "config_id": "d",
        "now_ms": 0,
        "strategy": "nearest_car",
        "request": {"request_id": "R1", "time_s": 0.0, "src": src, "dst": dst},
        "cars": snaps,
    }
    return configure, allocate


@settings(max_examples=300, deadline=None)
@given(scenario())
def test_cpp_equals_reference(case: tuple[dict[str, Any], dict[str, Any]]) -> None:
    configure, msg = case
    t = LoopbackTransport()
    assert t.call(configure, 1000)["type"] == "configure_ok"
    reply = t.call(msg, 1000)
    try:
        expect = reference_answer(configure, msg)
    except ValueError:
        assert (reply["type"], reply["code"]) == ("error", "bad_message")
        return
    finally:
        t.close()
    assert {
        "elevator_id": reply["response"]["elevator_id"],
        "costs_ms": reply["costs_ms"],
    } == expect


def test_next_stop_fifo_matches_reference() -> None:
    from tests.reference.route import NO_STOP, next_stop_fifo

    core = corelib.load()
    for onboard, waiting in [([5], [[1, 2]]), ([], [[1, 2], [0, 3]]), ([], [])]:
        want = next_stop_fifo(onboard, waiting)
        got = core.next_stop_fifo(onboard, [w[0] for w in waiting])
        assert got == (None if want == NO_STOP else want)
