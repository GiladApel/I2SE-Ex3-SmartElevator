"""Golden runs: output.csv, the engine's trace records and the run counts, byte-exact. They pin
what output.csv alone does not: car events and loads in the trace, the counters in summary.json,
the boarding draws with a non-zero spread (ADR-0009), outage evacuations and full-car bounces.
Regenerate with `python -m tests.golden.runs` after an intended engine change."""

from __future__ import annotations

import json
from dataclasses import asdict, replace

from elevsim.alloc import make_allocator
from elevsim.contract import Request, format_output, load_config, read_requests, requests_csv
from elevsim.sim.engine import Outage, RunResult, Simulator, build_cars
from tests.helpers import BUILDINGS, GOLDEN, REPO

RUNS = GOLDEN / "runs"


def _outage_requests() -> list[Request]:
    """The first 40 calls of example_uniform_150, ten times denser."""
    config = load_config(BUILDINGS / "example.config.json")
    reqs = read_requests(REPO / "data" / "requests" / "example_uniform_150.csv", config)
    return [replace(r, time_ms=r.time_ms // 10) for r in reqs[:40]]


def _crowd_requests() -> list[Request]:
    """Twelve callers at floor 0 within a second: more than the two 4-person cars can carry."""
    return [Request(f"R{i + 1}", 100 * i, 0, 3 - i % 2) for i in range(12)]


# case -> (building, strategy, outages, requests when not stored as requests.csv)
CASES = {
    "hand_4x2": ("hand_4x2.json", "marginal_cost", []),
    "example_outage": ("example.config.json", "marginal_cost", [Outage(0, 15_000, 45_000)]),
    "hand_4x2_crowd": ("hand_4x2.json", "nearest_car", []),
}
BUILD = {"example_outage": _outage_requests, "hand_4x2_crowd": _crowd_requests}


def requests_for(case: str) -> list[Request]:
    config = load_config(BUILDINGS / CASES[case][0])
    if case in BUILD:
        return BUILD[case]()
    return read_requests(GOLDEN / case / "requests.csv", config)


def simulate(case: str) -> RunResult:
    building, strategy, outages = CASES[case]
    config = load_config(BUILDINGS / building)
    cars = build_cars(config)
    return Simulator(config, cars, make_allocator(strategy, cars), outages=outages).run(
        requests_for(case)
    )


def files(case: str) -> dict[str, str]:
    """The golden files of one case, by name."""
    r = simulate(case)
    counts = {k: v for k, v in asdict(r).items() if k not in ("rows", "trace")}
    out = {
        "output.csv": format_output(r.rows),
        "trace.jsonl": "".join(json.dumps(t, separators=(",", ":")) + "\n" for t in r.trace),
        "counts.json": json.dumps(counts, indent=1) + "\n",
    }
    if case in BUILD:
        out["requests.csv"] = requests_csv(requests_for(case))
    return out


def main() -> None:
    for case in CASES:
        for name, text in files(case).items():
            path = RUNS / case / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            print(path.relative_to(REPO))


if __name__ == "__main__":
    main()
