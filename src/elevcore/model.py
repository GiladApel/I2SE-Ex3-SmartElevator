MODE_IDLE = 0
MODE_MOVING = 1
MODE_OPEN = 2
MODE_CLOSING = 3
MODE_OUT = 4

DIR_DOWN = -1
DIR_NONE = 0
DIR_UP = 1


class CarStatic:
    """Static description of one car, as sent to the board in `configure` (DESIGN.md section 3)."""

    def __init__(
        self,
        idx: int,
        eid: str,
        floors: list[int],
        capacity: int,
        door_open_ms: int,
        door_close_ms: int,
        board_mean_ms: int,
        travel_ms: list[int],
        brake_ms: list[int],
    ) -> None:
        self.idx = idx
        self.eid = eid
        self.floors = floors
        self.capacity = capacity
        self.door_open_ms = door_open_ms
        self.door_close_ms = door_close_ms
        self.board_mean_ms = board_mean_ms
        self.travel_ms = travel_ms
        self.brake_ms = brake_ms

    def serves(self, floor: int) -> bool:
        return floor in self.floors

    def serves_both(self, src: int, dst: int) -> bool:
        return src in self.floors and dst in self.floors


class CarSnapshot:
    """Dynamic state of one car as seen by an allocator; no drawn random values (ADR-0009).

    Wire form: [mode, floor, dir, t_ms, target, aux_ms, waiting[[src, dst]...], onboard[dst...]].
    """

    def __init__(
        self,
        mode: int,
        floor: int,
        direction: int,
        t_ms: int,
        target: int,
        aux_ms: int,
        waiting: list[list[int]],
        onboard: list[int],
    ) -> None:
        self.mode = mode
        self.floor = floor
        self.direction = direction
        self.t_ms = t_ms
        self.target = target
        self.aux_ms = aux_ms
        self.waiting = waiting
        self.onboard = onboard

    def to_list(self) -> list[object]:
        return [
            self.mode,
            self.floor,
            self.direction,
            self.t_ms,
            self.target,
            self.aux_ms,
            [[p[0], p[1]] for p in self.waiting],
            list(self.onboard),
        ]


def snapshot_from_list(a: list[object]) -> CarSnapshot:
    waiting_raw = a[6]
    onboard_raw = a[7]
    if not isinstance(waiting_raw, list) or not isinstance(onboard_raw, list):
        raise ValueError("bad snapshot")
    waiting = [[int(p[0]), int(p[1])] for p in waiting_raw]
    onboard = [int(d) for d in onboard_raw]
    return CarSnapshot(
        as_int(a[0]),
        as_int(a[1]),
        as_int(a[2]),
        as_int(a[3]),
        as_int(a[4]),
        as_int(a[5]),
        waiting,
        onboard,
    )


def as_int(v: object) -> int:
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError("expected int")
    return v
