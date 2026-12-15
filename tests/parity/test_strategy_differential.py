"""Allocation: the C++ core (protocol handler, explain mode) == the Python reference for every
strategy, including the full candidate table of the decision trace."""

from __future__ import annotations

from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from elevsim.transport import LoopbackTransport
from tests.parity.test_route_differential import NOW, car_and_snapshot, ref_car
from tests.reference.model import snapshot_from_list
from tests.reference.strategies import RULES, allocate

STRATEGIES = sorted(RULES)


@st.composite
def fleet(draw: st.DrawFn) -> tuple[list[dict[str, Any]], list[list[Any]], list[int]]:
    cars, snaps = [], []
    for i in range(draw(st.integers(1, 3))):
        car, snap, _ = draw(car_and_snapshot())
        cars.append({**car, "id": f"E{i}"})
        snaps.append(snap)
    served = sorted({f for c in cars for f in c["floors"]})
    src = draw(st.sampled_from(served))
    dst = draw(st.sampled_from([f for f in served if f != src]))
    return cars, snaps, [src, dst]


@settings(max_examples=400, deadline=None)
@given(fleet(), st.sampled_from(STRATEGIES))
def test_cpp_decision_equals_reference(
    case: tuple[list[dict[str, Any]], list[list[Any]], list[int]], strategy: str
) -> None:
    cars, snaps, (src, dst) = case
    t = LoopbackTransport()
    try:
        conf = {"v": 1, "type": "configure", "seq": 1, "config_id": "d", "cars": cars}
        assert t.call(conf, 1000)["type"] == "configure_ok"
        msg = {
            "v": 1, "type": "allocate", "seq": 2, "config_id": "d", "now_ms": NOW,
            "strategy": strategy, "explain": True, "cars": snaps,
            "request": {"request_id": "R1", "time_s": 10.0, "src": src, "dst": dst},
        }  # fmt: skip
        reply = t.call(msg, 1000)
    finally:
        t.close()
    try:
        want = allocate(
            strategy, [ref_car(c) for c in cars], [snapshot_from_list(s) for s in snaps],
            src, dst, NOW,
        )  # fmt: skip
    except ValueError:
        assert reply["type"] == "error"
        return
    assert reply["type"] == "allocation", reply
    assert reply["response"]["elevator_id"] == cars[want.car_idx]["id"]
    assert reply["costs_ms"] == want.costs
    assert reply["candidates"] == want.candidates
    assert reply["capacity_relaxed"] == want.capacity_relaxed
