"""Request generator: requests.csv from the contract JSON (spec item 7).

v0 (C1): uniform random calls over servable floor pairs. Card C7 adds the traffic profiles.
"""

from __future__ import annotations

import random

from elevsim.contract import Request, SimulationConfig


def servable_pairs(config: SimulationConfig) -> list[tuple[int, int]]:
    """All (src, dst) with src != dst that at least one elevator serves (contract rule 6)."""
    floors = config.building.floors
    return [
        (s, d)
        for s in floors
        for d in floors
        if s != d and any(e.serves(s) and e.serves(d) for e in config.building.elevators)
    ]


def generate_uniform(
    config: SimulationConfig, n: int, duration_s: int, k: int = 0
) -> list[Request]:
    rng = random.Random(f"gen:{config.seed}:uniform:{k}")
    pairs = servable_pairs(config)
    if not pairs:
        raise ValueError("no servable floor pair in this building")
    times = sorted(rng.randrange(duration_s * 1000 + 1) for _ in range(n))
    reqs = []
    for i, t in enumerate(times, start=1):
        s, d = rng.choice(pairs)
        reqs.append(Request(f"R{i}", t, s, d))
    reqs.sort(key=lambda r: (r.time_ms, r.request_id))
    return reqs
