"""SimulationConfig: schema + contract §13 rules (one negative test per rule)."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from typing import Any

import pytest

from elevsim.contract import ContractError, SimulationConfig, parse_config, validate_config
from tests.helpers import BUILDINGS


def example_obj() -> dict[str, Any]:
    obj: dict[str, Any] = json.loads((BUILDINGS / "example.config.json").read_text("utf-8"))
    return obj


def test_example_config_is_valid(example_config: SimulationConfig) -> None:
    b = example_config.building
    assert example_config.seed == 42
    assert b.floors == tuple(range(-2, 21))
    assert b.lobby_floor == 0
    e1, e2 = b.elevators
    assert (e1.id, e1.door_open_ms, e1.door_close_ms, e1.board_min_ms) == ("E1", 2000, 2500, 300)
    assert e2.floors == (0, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20)
    assert e2.initial_floor == 10


def mutate(change: Callable[[dict[str, Any]], None]) -> list[str]:
    obj = copy.deepcopy(example_obj())
    change(obj)
    return validate_config(obj)


def _e(obj: dict[str, Any], i: int = 0) -> dict[str, Any]:
    e: dict[str, Any] = obj["building"]["elevators"][i]
    return e


RULE_CASES: list[tuple[str, Callable[[dict[str, Any]], None]]] = [
    ("rule 1", lambda o: _e(o, 1).update(id="E1")),
    ("rule 2", lambda o: _e(o).update(floors={"min": -2, "max": 25})),
    ("rule 3", lambda o: _e(o, 1).update(initial_floor=5)),
    ("rule 4", lambda o: _e(o).update(floors={"min": 5, "max": 1})),
    ("building: floor range", lambda o: o["building"].update(floors={"min": 20, "max": -2})),
    ("rule 5", lambda o: _e(o)["boarding_time_s"].update(min=2.0)),
    ("rule 7", lambda o: o["building"]["metadata"].update(lobby_floor=99)),
]


@pytest.mark.parametrize(("rule", "change"), RULE_CASES, ids=[r for r, _ in RULE_CASES])
def test_contract_rules_rejected(rule: str, change: Callable[[dict[str, Any]], None]) -> None:
    errors = mutate(change)
    assert any(rule in e for e in errors), errors


@pytest.mark.parametrize(
    "change",
    [
        lambda o: o.update(extra=1),
        lambda o: o["building"].update(colour="red"),
        lambda o: _e(o).update(speed=1),
        lambda o: _e(o)["boarding_time_s"].update(median=1),
        lambda o: o["building"]["metadata"].update(owner="x"),
    ],
)
def test_extra_keys_forbidden(change: Callable[[dict[str, Any]], None]) -> None:
    errors = mutate(change)
    assert errors and all(e.startswith("schema") for e in errors)


@pytest.mark.parametrize(
    "change",
    [
        lambda o: o.pop("seed"),
        lambda o: _e(o).update(max_persons=0),
        lambda o: _e(o).update(max_speed_floors_per_s=0),
        lambda o: _e(o).update(floors=[]),
        lambda o: _e(o).update(floors=[1, 1]),
        lambda o: o["building"].update(elevators=[]),
    ],
)
def test_schema_violations(change: Callable[[dict[str, Any]], None]) -> None:
    assert mutate(change)


def test_parse_config_raises_with_all_errors() -> None:
    obj = example_obj()
    _e(obj, 1)["id"] = "E1"
    obj["building"]["metadata"]["lobby_floor"] = 99
    with pytest.raises(ContractError) as info:
        parse_config(json.dumps(obj))
    assert len(info.value.errors) == 2


def test_floor_list_is_sorted() -> None:
    obj = example_obj()
    _e(obj, 1)["floors"] = [20, 0, 10]
    _e(obj, 1)["initial_floor"] = 10
    config = parse_config(json.dumps(obj))
    assert config.building.elevators[1].floors == (0, 10, 20)
