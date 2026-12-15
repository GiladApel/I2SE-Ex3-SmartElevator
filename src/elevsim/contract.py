"""Class-contract I/O: SimulationConfig, requests.csv, output.csv (docs/CONTRACT.md).

Times are integer milliseconds internally (ADR-0002); JSON numbers are parsed as Decimal so
that no float rounding happens on the way in.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import warnings
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from elevsim import SCHEMAS_DIR

REQUESTS_HEADER = ["request_id", "time_s", "src", "dst"]
OUTPUT_HEADER = ["request_id", "time_s", "src", "dst", "elevator_id", "event", "floor"]
EVENTS = ("ASSIGN", "PICKUP", "DROPOFF")
RETRY_ID = re.compile(r"-retry\d+$")


class ContractError(ValueError):
    """Input violates the class contract; `errors` lists every problem found."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


@dataclass(frozen=True)
class ElevatorSpec:
    id: str
    floors: tuple[int, ...]
    initial_floor: int
    max_weight_kg: float
    max_persons: int
    door_open_ms: int
    door_close_ms: int
    max_speed: float
    accel: float
    board_mean_s: float
    board_std_s: float
    board_min_ms: int

    def serves(self, floor: int) -> bool:
        return floor in self.floors


@dataclass(frozen=True)
class Building:
    name: str
    floors: tuple[int, ...]
    lobby_floor: int | None
    occupants: int | None
    elevators: tuple[ElevatorSpec, ...]


@dataclass(frozen=True)
class SimulationConfig:
    seed: int
    building: Building
    sha256: str


@dataclass(frozen=True)
class Request:
    request_id: str
    time_ms: int
    src: int
    dst: int


@dataclass(frozen=True)
class OutputRow:
    request_id: str
    time_ms: int
    src: int
    dst: int
    elevator_id: str
    event: str
    floor: int


# --- time -----------------------------------------------------------------------------------


def seconds_to_ms(value: Decimal | int, what: str = "time") -> int:
    """Exact seconds -> integer ms, rounded half-up; warns when finer than 1 ms."""
    try:
        d = Decimal(value)
    except InvalidOperation as exc:
        raise ContractError([f"{what}: not a number: {value!r}"]) from exc
    if not d.is_finite():
        raise ContractError([f"{what}: not finite: {value!r}"])
    scaled = d * 1000
    ms = int(scaled.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    if scaled != ms:
        warnings.warn(f"{what} {value} is finer than 1 ms; rounded to {ms} ms", stacklevel=2)
    return ms


def parse_ms(text: str) -> int:
    """Decimal seconds as written in the CSV -> integer ms (must be >= 0)."""
    try:
        d = Decimal(text.strip())
    except InvalidOperation as exc:
        raise ContractError([f"time_s: not a number: {text!r}"]) from exc
    ms = seconds_to_ms(d, "time_s")
    if ms < 0:
        raise ContractError([f"time_s: negative: {text!r}"])
    return ms


def format_ms(ms: int) -> str:
    """Integer ms -> 's.mmm' without any float formatting."""
    if ms < 0:
        raise ValueError(f"negative time {ms}")
    return f"{ms // 1000}.{ms % 1000:03d}"


# --- config ---------------------------------------------------------------------------------


@cache
def _schema() -> dict[str, Any]:
    with open(SCHEMAS_DIR / "elevator-contract.schema.json", encoding="utf-8") as f:
        schema: dict[str, Any] = json.load(f)
    return schema


def contract_validator(definition: str | None = None) -> Draft202012Validator:
    """Validator for the config root, or for one `$defs` entry such as 'Request'."""
    schema = _schema()
    if definition is not None:
        schema = {**schema, "$ref": f"#/$defs/{definition}"}
    return Draft202012Validator(schema)


def _floors(spec: Any) -> tuple[list[int], list[str]]:
    if isinstance(spec, dict):
        lo, hi = int(spec["min"]), int(spec["max"])
        if hi < lo:
            return [], [f"floor range max {hi} < min {lo}"]
        return list(range(lo, hi + 1)), []
    return sorted(int(f) for f in spec), []


def validate_config(obj: Any) -> list[str]:
    """Schema errors plus the contract §13 rules 1-5 and 7 (rules 6 and 8 need requests)."""
    errors = [
        f"schema: {'/'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message}"
        for e in sorted(contract_validator().iter_errors(obj), key=lambda e: list(e.path))
    ]
    if errors:
        return errors
    b = obj["building"]
    bfloors, errs = _floors(b["floors"])
    errors += [f"building: {m}" for m in errs]
    seen: set[str] = set()
    for e in b["elevators"]:
        eid = e["id"]
        if eid in seen:
            errors.append(f"rule 1: duplicate elevator id {eid!r}")
        seen.add(eid)
        efloors, errs = _floors(e["floors"])
        errors += [f"elevator {eid}: rule 4: {m}" for m in errs]
        extra = sorted(set(efloors) - set(bfloors))
        if extra:
            errors.append(f"rule 2: elevator {eid} floors {extra} are not building floors")
        if e["initial_floor"] not in efloors:
            errors.append(f"rule 3: elevator {eid} initial_floor {e['initial_floor']} not served")
        bt = e["boarding_time_s"]
        if bt["min"] > bt["mean"]:
            errors.append(f"rule 5: elevator {eid} boarding min > mean")
    lobby = b.get("metadata", {}).get("lobby_floor")
    if lobby is not None and lobby not in bfloors:
        errors.append(f"rule 7: lobby_floor {lobby} is not a building floor")
    return errors


def parse_config(text: str, sha256: str = "") -> SimulationConfig:
    obj = json.loads(text, parse_float=Decimal)
    errors = validate_config(obj)
    if errors:
        raise ContractError(errors)
    b = obj["building"]
    elevators = []
    for e in b["elevators"]:
        bt = e["boarding_time_s"]
        elevators.append(
            ElevatorSpec(
                id=e["id"],
                floors=tuple(_floors(e["floors"])[0]),
                initial_floor=int(e["initial_floor"]),
                max_weight_kg=float(e["max_weight_kg"]),
                max_persons=int(e["max_persons"]),
                door_open_ms=seconds_to_ms(e["door_open_s"], "door_open_s"),
                door_close_ms=seconds_to_ms(e["door_close_s"], "door_close_s"),
                max_speed=float(e["max_speed_floors_per_s"]),
                accel=float(e["acceleration_floors_per_s2"]),
                board_mean_s=float(bt["mean"]),
                board_std_s=float(bt["std"]),
                board_min_ms=seconds_to_ms(bt["min"], "boarding min"),
            )
        )
    meta = b.get("metadata", {})
    building = Building(
        name=b["name"],
        floors=tuple(_floors(b["floors"])[0]),
        lobby_floor=meta.get("lobby_floor"),
        occupants=meta.get("occupants"),
        elevators=tuple(elevators),
    )
    return SimulationConfig(seed=int(obj["seed"]), building=building, sha256=sha256)


def load_config(path: Path) -> SimulationConfig:
    data = Path(path).read_bytes()
    return parse_config(data.decode("utf-8"), hashlib.sha256(data).hexdigest())


# --- CSV ------------------------------------------------------------------------------------


def _read_csv(path: Path, header: list[str]) -> list[list[str]]:
    text = Path(path).read_text(encoding="utf-8-sig")
    rows = [r for r in csv.reader(io.StringIO(text), strict=True) if r]
    if not rows or rows[0] != header:
        found = rows[0] if rows else "<empty file>"
        raise ContractError([f"{path}: header must be {','.join(header)}; found {found}"])
    for n, r in enumerate(rows[1:], start=2):
        if len(r) != len(header):
            raise ContractError([f"{path}:{n}: expected {len(header)} columns, got {len(r)}"])
    return rows[1:]


def _int(text: str, what: str) -> int:
    try:
        return int(text)
    except ValueError as exc:
        raise ContractError([f"{what}: not an integer: {text!r}"]) from exc


def read_requests(path: Path, config: SimulationConfig | None = None) -> list[Request]:
    """Strict reader for requests.csv (contract §11); with a config, also checks rule 6."""
    reqs = [
        Request(r[0], parse_ms(r[1]), _int(r[2], "src"), _int(r[3], "dst"))
        for r in _read_csv(path, REQUESTS_HEADER)
    ]
    errors = check_requests(reqs, config)
    if errors:
        raise ContractError(errors)
    return reqs


def check_requests(reqs: list[Request], config: SimulationConfig | None) -> list[str]:
    errors: list[str] = []
    seen: set[str] = set()
    prev: tuple[int, str] | None = None
    for r in reqs:
        if not r.request_id:
            errors.append("empty request_id")
        if r.request_id in seen:
            errors.append(f"duplicate request_id {r.request_id!r}")
        seen.add(r.request_id)
        if RETRY_ID.search(r.request_id):
            errors.append(f"{r.request_id}: ids ending in -retry<k> are reserved (ADR-0008)")
        key = (r.time_ms, r.request_id)
        if prev is not None and key < prev:
            errors.append(f"{r.request_id}: rows must be sorted by time_s, then request_id")
        prev = key
        if r.src == r.dst:
            errors.append(f"rule 6: {r.request_id}: src == dst")
        elif config is not None and not any(
            e.serves(r.src) and e.serves(r.dst) for e in config.building.elevators
        ):
            errors.append(f"rule 6: {r.request_id}: no elevator serves both {r.src} and {r.dst}")
    return errors


def requests_csv(reqs: list[Request]) -> str:
    lines = [",".join(REQUESTS_HEADER)]
    lines += [f"{r.request_id},{format_ms(r.time_ms)},{r.src},{r.dst}" for r in reqs]
    return "\n".join(lines) + "\n"


def write_requests(path: Path, reqs: list[Request]) -> None:
    Path(path).write_text(requests_csv(reqs), encoding="utf-8", newline="\n")


def format_output(rows: list[OutputRow]) -> str:
    lines = [",".join(OUTPUT_HEADER)]
    lines += [
        f"{r.request_id},{format_ms(r.time_ms)},{r.src},{r.dst},{r.elevator_id},{r.event},{r.floor}"
        for r in rows
    ]
    return "\n".join(lines) + "\n"


def write_output(path: Path, rows: list[OutputRow]) -> None:
    Path(path).write_text(format_output(rows), encoding="utf-8", newline="\n")


def read_output(path: Path) -> list[OutputRow]:
    out = []
    for n, r in enumerate(_read_csv(path, OUTPUT_HEADER), start=2):
        if r[5] not in EVENTS:
            raise ContractError([f"{path}:{n}: event must be one of {EVENTS}, got {r[5]!r}"])
        out.append(
            OutputRow(
                r[0],
                parse_ms(r[1]),
                _int(r[2], "src"),
                _int(r[3], "dst"),
                r[4],
                r[5],
                _int(r[6], "floor"),
            )
        )
    return out
