from __future__ import annotations

import pytest

from elevsim.contract import SimulationConfig, load_config
from tests.helpers import BUILDINGS


@pytest.fixture
def example_config() -> SimulationConfig:
    return load_config(BUILDINGS / "example.config.json")


@pytest.fixture
def std0_config() -> SimulationConfig:
    return load_config(BUILDINGS / "example_std0.json")


@pytest.fixture
def hand_config() -> SimulationConfig:
    return load_config(BUILDINGS / "hand_4x2.json")
