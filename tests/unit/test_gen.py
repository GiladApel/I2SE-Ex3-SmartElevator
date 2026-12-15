from __future__ import annotations

import json

import pytest

from elevsim.contract import SimulationConfig, check_requests, parse_config
from elevsim.gen import generate_uniform, servable_pairs
from tests.helpers import BUILDINGS


def test_generator_is_deterministic(example_config: SimulationConfig) -> None:
    a = generate_uniform(example_config, 100, 600, k=0)
    assert a == generate_uniform(example_config, 100, 600, k=0)
    assert a != generate_uniform(example_config, 100, 600, k=1)


def test_generated_requests_are_contract_valid(example_config: SimulationConfig) -> None:
    reqs = generate_uniform(example_config, 500, 60)
    assert len(reqs) == 500
    assert check_requests(reqs, example_config) == []
    assert all(0 <= r.time_ms <= 60_000 for r in reqs)


def test_servable_pairs_respect_restricted_floors(example_config: SimulationConfig) -> None:
    pairs = servable_pairs(example_config)
    assert (5, 7) in pairs  # E1 serves both
    assert all(s != d for s, d in pairs)
    assert len(pairs) == 23 * 22  # E1 serves every floor of -2..20


def test_no_servable_pair_raises() -> None:
    obj = json.loads((BUILDINGS / "hand_4x2.json").read_text("utf-8"))
    for e in obj["building"]["elevators"]:
        e["floors"] = [e["initial_floor"]]
    with pytest.raises(ValueError, match="servable"):
        generate_uniform(parse_config(json.dumps(obj)), 5, 10)
