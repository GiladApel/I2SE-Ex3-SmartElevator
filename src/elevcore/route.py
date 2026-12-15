"""Stop ordering. v0 (walking skeleton): one passenger at a time, first come first served.

Card C3 replaces this with the directional sweep of ADR-0004.
"""

NO_STOP = -1000000


def next_stop_fifo(onboard: list[int], waiting: list[list[int]]) -> int:
    """Next floor to serve: the rider's destination, else the first waiting passenger's source."""
    if len(onboard) > 0:
        return onboard[0]
    if len(waiting) > 0:
        return waiting[0][0]
    return NO_STOP
