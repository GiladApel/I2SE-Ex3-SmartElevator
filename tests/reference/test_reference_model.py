from __future__ import annotations

import pytest

from tests.reference.model import MODE_MOVING, CarSnapshot, snapshot_from_list
from tests.reference.route import NO_STOP, next_stop_fifo


def test_snapshot_wire_round_trip() -> None:
    snap = CarSnapshot(MODE_MOVING, 0, 1, 3000, 3, 0, [[1, 2], [0, 3]], [3])
    wire = snap.to_list()
    assert wire == [MODE_MOVING, 0, 1, 3000, 3, 0, [[1, 2], [0, 3]], [3]]
    assert snapshot_from_list(wire).to_list() == wire


@pytest.mark.parametrize(
    "bad",
    [
        [1, 0, 1, 3000, 3, 0, "x", []],
        [True, 0, 1, 3000, 3, 0, [], []],
        [1.5, 0, 1, 3000, 3, 0, [], []],
    ],
)
def test_snapshot_rejects_bad_wire(bad: list[object]) -> None:
    with pytest.raises(ValueError):
        snapshot_from_list(bad)


def test_next_stop_fifo() -> None:
    assert next_stop_fifo([5], [[1, 2]]) == 5
    assert next_stop_fifo([], [[1, 2], [0, 3]]) == 1
    assert next_stop_fifo([], []) == NO_STOP
