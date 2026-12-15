"""Run configuration (schemas/run-config.schema.json): our own settings next to the frozen
contract, e.g. outage windows, limits and passenger weight (ADR-0007, ADR-0008, ADR-0010)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from elevsim import SCHEMAS_DIR
from elevsim.alloc import LinkConfig
from elevsim.contract import ContractError, SimulationConfig, seconds_to_ms
from elevsim.sim.engine import Limits, Outage


@dataclass(frozen=True)
class RunConfig:
    name: str
    contract_config: Path
    requests: Path
    strategy: str
    passenger_kg: float = 75.0
    outages: list[dict[str, Any]] = field(default_factory=list)
    limits: Limits = field(default_factory=Limits)
    output_dir: Path | None = None
    remote: LinkConfig | None = None


@cache
def _validator(definition: str | None) -> Draft202012Validator:
    schema: dict[str, Any] = json.loads((SCHEMAS_DIR / "run-config.schema.json").read_text("utf-8"))
    if definition is None:
        return Draft202012Validator(schema)
    return Draft202012Validator({"$defs": schema["$defs"], "$ref": f"#/$defs/{definition}"})


def load_validated(path: Path, definition: str | None, label: str) -> dict[str, Any]:
    """Parse a JSON file (decimals kept exact) and validate it against the run-config schema
    or one of its `$defs`."""
    obj: dict[str, Any] = json.loads(Path(path).read_text("utf-8"), parse_float=Decimal)
    errors = [f"{label}: {e.message}" for e in _validator(definition).iter_errors(obj)]
    if errors:
        raise ContractError(errors)
    return obj


def load_run_config(path: Path) -> RunConfig:
    obj = load_validated(path, None, "run config")
    out = obj.get("output_dir")
    return RunConfig(
        name=obj["name"],
        contract_config=Path(obj["contract_config"]),
        requests=Path(obj["requests"]),
        strategy=obj["strategy"],
        passenger_kg=float(obj.get("passenger_kg", 75)),
        outages=obj.get("outages", []),
        limits=parse_limits(obj.get("limits", {})),
        output_dir=Path(out) if out else None,
        remote=LinkConfig(**obj["remote"]) if "remote" in obj else None,
    )


def parse_limits(lim: dict[str, Any]) -> Limits:
    return Limits(
        max_retries_per_passenger=lim.get("max_retries_per_passenger", 20),
        drain_horizon_ms=seconds_to_ms(lim.get("drain_horizon_s", 7200), "drain_horizon_s"),
        max_events_same_time=lim.get("max_events_same_time", 100_000),
    )


def resolve_outages(raw: list[dict[str, Any]], config: SimulationConfig) -> list[Outage]:
    ids = [e.id for e in config.building.elevators]
    outages = []
    for o in raw:
        if o["elevator_id"] not in ids:
            raise ContractError([f"outage: unknown elevator {o['elevator_id']!r}"])
        start = seconds_to_ms(o["start_s"], "outage start_s")
        end = seconds_to_ms(o["end_s"], "outage end_s")
        if end <= start:
            raise ContractError([f"outage of {o['elevator_id']}: end_s must be after start_s"])
        outages.append(Outage(ids.index(o["elevator_id"]), start, end))
    return outages
