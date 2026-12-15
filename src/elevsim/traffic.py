"""Traffic profiles and the request generator (spec item 7, ADR-0016).

A profile mixes incoming (lobby -> floor), outgoing (floor -> lobby) and inter-floor calls with
Poisson arrivals. Rates are a percentage of the building's occupants per 5 minutes (CIBSE Guide D
style) or absolute calls per minute, scaled by a load factor. Default shares follow Barney &
Al-Sharif (2016) and Siikonen (1997); exact defaults are our ASSUMPTION (configs/traffic/).
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, replace
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from elevsim import SCHEMAS_DIR
from elevsim.contract import ContractError, Request, SimulationConfig


@dataclass(frozen=True)
class TrafficProfile:
    profile: str
    duration_s: float
    incoming: float
    outgoing: float
    inter_floor: float
    rate_pct_occupants_per_5min: float | None = None
    rate_per_min: float | None = None
    load_factor: float = 1.0
    lobby_floor: int | None = None

    def scaled(self, load_factor: float) -> TrafficProfile:
        return replace(self, load_factor=load_factor)


@cache
def _validator() -> Draft202012Validator:
    schema: dict[str, Any] = json.loads((SCHEMAS_DIR / "run-config.schema.json").read_text("utf-8"))
    return Draft202012Validator({**schema, "$ref": "#/$defs/TrafficProfile"})


def load_profile(path: Path) -> TrafficProfile:
    obj = json.loads(Path(path).read_text("utf-8"), parse_float=Decimal)
    errors = [f"traffic profile: {e.message}" for e in _validator().iter_errors(obj)]
    if errors:
        raise ContractError(errors)
    shares = obj["shares"]
    total = sum(float(shares[k]) for k in ("incoming", "outgoing", "inter_floor"))
    if abs(total - 1.0) > 1e-9:
        raise ContractError([f"traffic profile: shares sum to {total}, not 1"])

    def opt(key: str) -> float | None:
        return float(obj[key]) if key in obj else None

    return TrafficProfile(
        profile=obj["profile"],
        duration_s=float(obj["duration_s"]),
        incoming=float(shares["incoming"]),
        outgoing=float(shares["outgoing"]),
        inter_floor=float(shares["inter_floor"]),
        rate_pct_occupants_per_5min=opt("rate_pct_occupants_per_5min"),
        rate_per_min=opt("rate_per_min"),
        load_factor=float(obj.get("load_factor", 1)),
        lobby_floor=obj.get("lobby_floor"),
    )


def arrivals_per_s(profile: TrafficProfile, config: SimulationConfig) -> float:
    if profile.rate_per_min is not None:
        base = profile.rate_per_min / 60
    else:
        occupants = config.building.occupants
        if occupants is None or profile.rate_pct_occupants_per_5min is None:
            raise ContractError(["traffic profile: a % rate needs building.metadata.occupants"])
        base = occupants * profile.rate_pct_occupants_per_5min / 100 / 300
    return base * profile.load_factor


def _servable(config: SimulationConfig, s: int, d: int) -> bool:
    return s != d and any(e.serves(s) and e.serves(d) for e in config.building.elevators)


def generate(config: SimulationConfig, profile: TrafficProfile, k: int = 0) -> list[Request]:
    """Poisson arrivals over the profile's duration; replicate k gives an independent stream."""
    lobby = profile.lobby_floor if profile.lobby_floor is not None else config.building.lobby_floor
    if lobby is None:
        raise ContractError(["traffic profile: no lobby floor (profile or building metadata)"])
    others = [f for f in config.building.floors if f != lobby]
    incoming = [f for f in others if _servable(config, lobby, f)]
    outgoing = [f for f in others if _servable(config, f, lobby)]
    inter = [(s, d) for s in others for d in others if _servable(config, s, d)]
    rate = arrivals_per_s(profile, config)
    rng = random.Random(f"gen:{config.seed}:{profile.profile}:{profile.load_factor}:{k}")
    reqs: list[Request] = []
    t = 0.0
    while True:
        t += rng.expovariate(rate)
        if t > profile.duration_s:
            break
        u = rng.random()
        if u < profile.incoming and incoming:
            src, dst = lobby, rng.choice(incoming)
        elif u < profile.incoming + profile.outgoing and outgoing:
            src, dst = rng.choice(outgoing), lobby
        elif inter:
            src, dst = rng.choice(inter)
        else:
            continue
        reqs.append(Request(f"R{len(reqs) + 1}", math.floor(t * 1000 + 0.5), src, dst))
    reqs.sort(key=lambda r: (r.time_ms, r.request_id))
    return reqs
