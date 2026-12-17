"""`elevsim replay`: run a session exported from the viewer's live simulation on the PC (ADR-0018).

The browser exports its requests, outages and each method's output.csv up to the moment of export.
The PC engine runs the same inputs; every row up to that moment must be the same byte for byte.
An outage still open at export ends 1 ms after it in the file: it never decided an allocation,
because the viewer keeps at least one car in service.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from elevsim.alloc import make_allocator
from elevsim.contract import format_output, load_config, read_requests, seconds_to_ms
from elevsim.runconfig import load_validated, resolve_outages
from elevsim.sim.engine import Simulator, build_cars


@dataclass(frozen=True)
class Replayed:
    strategy: str
    rows: int  # rows up to the export time
    first_difference: int | None  # 1-based line of output.csv, None when identical


def replay(session: Path, work: Path) -> tuple[int, list[Replayed]]:
    """(export time in ms, one result per method). `work` receives the session's requests.csv."""
    obj = load_validated(session, "LiveSession", "live session")
    config = load_config(Path(obj["building"]))
    work.mkdir(parents=True, exist_ok=True)
    requests = work / "requests.csv"
    requests.write_text(obj["requests_csv"], encoding="utf-8", newline="\n")
    reqs = read_requests(requests, config)
    outages = resolve_outages(obj["outages"], config)
    until = seconds_to_ms(obj["until_s"], "until_s")
    out = []
    for run in obj["runs"]:
        cars = build_cars(config)
        sim = Simulator(config, cars, make_allocator(run["strategy"], cars), outages=outages)
        rows = [r for r in sim.run(reqs).rows if r.time_ms <= until]
        mine = format_output(rows).splitlines()
        theirs = run["output_csv"].splitlines()
        lines = range(max(len(mine), len(theirs)))
        diff = next((i + 1 for i in lines if mine[i : i + 1] != theirs[i : i + 1]), None)
        out.append(Replayed(run["strategy"], len(rows), diff))
    return until, out
