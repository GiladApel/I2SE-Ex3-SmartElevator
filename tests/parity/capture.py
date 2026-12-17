"""Parity vectors: real allocate messages captured from a simulation (TESTING.md section 4)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from elevsim.alloc import Decision, RoundRobin
from elevsim.carmodel import CarSnapshot, CarStatic
from elevsim.contract import Request, SimulationConfig, format_ms
from elevsim.gen import generate_uniform
from elevsim.sim.engine import Outage, Simulator, build_cars

CONFIG_ID = "parity"


def configure_msg(cars: Sequence[CarStatic], seq: int = 1) -> dict[str, Any]:
    return {
        "v": 1,
        "type": "configure",
        "seq": seq,
        "config_id": CONFIG_ID,
        "cars": [
            {
                "id": c.eid,
                "floors": c.floors,
                "capacity": c.capacity,
                "door_open_ms": c.door_open_ms,
                "door_close_ms": c.door_close_ms,
                "board_mean_ms": c.board_mean_ms,
                "travel_ms": c.travel_ms,
                "brake_ms": c.brake_ms,
            }
            for c in cars
        ],
    }


def allocate_msgs(
    config: SimulationConfig,
    n: int,
    strategy: str = "nearest_car",
    first_seq: int = 10,
    horizon_s: int | None = None,
    outages: Sequence[Outage] = (),
) -> tuple[list[CarStatic], list[dict[str, Any]]]:
    """Run a simulation and capture the snapshot seen at every call as an allocate message."""
    cars = build_cars(config)
    captured: list[dict[str, Any]] = []
    rr = RoundRobin(cars)

    class Capture:
        name = "capture"

        def allocate(
            self, request: Request, snapshots: Sequence[CarSnapshot], now_ms: int
        ) -> Decision:
            captured.append(
                {
                    "v": 1,
                    "type": "allocate",
                    "seq": first_seq + len(captured),
                    "config_id": CONFIG_ID,
                    "now_ms": now_ms,
                    "strategy": strategy,
                    "request": {
                        "request_id": request.request_id,
                        "time_s": float(format_ms(request.time_ms)),
                        "src": request.src,
                        "dst": request.dst,
                    },
                    "cars": [s.to_list() for s in snapshots],
                }
            )
            return rr.allocate(request, snapshots, now_ms)

    reqs = generate_uniform(config, n, horizon_s or max(60, n))
    Simulator(config, cars, Capture(), outages=outages).run(reqs)
    return cars, captured
