from __future__ import annotations

import os

import pytest
from hypothesis import settings

from elevsim.contract import SimulationConfig, load_config
from tests.helpers import BUILDINGS

# Mutation runs (tests/mutation) need the same examples for every mutant.
settings.register_profile("mutation", derandomize=True, database=None)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "default"))


@pytest.fixture
def example_config() -> SimulationConfig:
    return load_config(BUILDINGS / "example.config.json")


@pytest.fixture
def std0_config() -> SimulationConfig:
    return load_config(BUILDINGS / "example_std0.json")


@pytest.fixture
def hand_config() -> SimulationConfig:
    return load_config(BUILDINGS / "hand_4x2.json")
