"""Traffic profiles and the Poisson generator (ADR-0016, ADR-0009)."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from elevsim.contract import ContractError, SimulationConfig, check_requests, load_config
from elevsim.traffic import TrafficProfile, arrivals_per_s, generate, load_profile
from tests.helpers import BUILDINGS, REPO

TRAFFIC = REPO / "configs" / "traffic"
PROFILES = ("up_peak", "down_peak", "lunch", "inter_floor")


@pytest.fixture
def office() -> SimulationConfig:
    return load_config(BUILDINGS / "office_21f_6c.json")


def write(tmp_path: Path, obj: dict[str, object]) -> Path:
    path = tmp_path / "p.json"
    path.write_text(json.dumps(obj), encoding="utf-8")
    return path


def profile(**kw: object) -> dict[str, object]:
    base: dict[str, object] = {
        "profile": "lunch",
        "duration_s": 600,
        "shares": {"incoming": 0.4, "outgoing": 0.4, "inter_floor": 0.2},
        "rate_per_min": 30,
    }
    return base | kw


@pytest.mark.parametrize("name", PROFILES)
def test_shipped_profiles_load(name: str) -> None:
    p = load_profile(TRAFFIC / f"{name}.json")
    assert p.profile == name
    assert p.incoming + p.outgoing + p.inter_floor == pytest.approx(1)


@pytest.mark.parametrize(
    ("obj", "message"),
    [
        (profile(shares={"incoming": 0.5, "outgoing": 0.4, "inter_floor": 0.2}), "sum to"),
        (profile(rate_pct_occupants_per_5min=10), "valid under each of"),
        ({k: v for k, v in profile().items() if k != "rate_per_min"}, "is not valid under any"),
        (profile(color="red"), "Additional properties"),
        (profile(profile="night"), "is not one of"),
    ],
)
def test_bad_profiles_are_rejected(tmp_path: Path, obj: dict[str, object], message: str) -> None:
    with pytest.raises(ContractError, match=message):
        load_profile(write(tmp_path, obj))


def test_rate_from_occupants_and_load(office: SimulationConfig) -> None:
    up = load_profile(TRAFFIC / "up_peak.json")  # 12 % of 1000 occupants per 5 min
    assert arrivals_per_s(up, office) == pytest.approx(0.4)
    assert arrivals_per_s(up.scaled(1.5), office) == pytest.approx(0.6)
    absolute = TrafficProfile("lunch", 60, 0.4, 0.4, 0.2, rate_per_min=30)
    assert arrivals_per_s(absolute, office) == pytest.approx(0.5)


def test_percent_rate_needs_occupants(office: SimulationConfig) -> None:
    up = load_profile(TRAFFIC / "up_peak.json")
    no_occ = replace(office, building=replace(office.building, occupants=None))
    with pytest.raises(ContractError, match="occupants"):
        generate(no_occ, up)


def test_lobby_is_required(office: SimulationConfig) -> None:
    no_lobby = replace(office, building=replace(office.building, lobby_floor=None))
    with pytest.raises(ContractError, match="lobby"):
        generate(no_lobby, load_profile(TRAFFIC / "lunch.json"))


@pytest.mark.parametrize("name", PROFILES)
def test_count_and_shares_match_the_profile(office: SimulationConfig, name: str) -> None:
    p = replace(load_profile(TRAFFIC / f"{name}.json"), duration_s=4 * 3600)
    reqs = generate(office, p)
    expected = arrivals_per_s(p, office) * p.duration_s
    assert abs(len(reqs) - expected) < 4 * expected**0.5  # Poisson: 4 sigma
    incoming = sum(r.src == 0 for r in reqs) / len(reqs)
    outgoing = sum(r.dst == 0 for r in reqs) / len(reqs)
    assert incoming == pytest.approx(p.incoming, abs=0.03)
    assert outgoing == pytest.approx(p.outgoing, abs=0.03)
    assert 1 - incoming - outgoing == pytest.approx(p.inter_floor, abs=0.03)


def test_requests_are_contract_valid_and_inside_the_window(office: SimulationConfig) -> None:
    p = load_profile(TRAFFIC / "lunch.json").scaled(2.0)
    reqs = generate(office, p)
    assert check_requests(reqs, office) == []
    assert all(0 < r.time_ms <= p.duration_s * 1000 for r in reqs)
    assert sorted(int(r.request_id[1:]) for r in reqs) == list(range(1, len(reqs) + 1))


def test_only_servable_pairs_with_restricted_floors(tmp_path: Path) -> None:
    """example.config.json: E2 skips -2..9 but E1 serves all, so every floor stays reachable;
    with E1 removed, floors E2 does not serve must never appear."""
    obj = json.loads((BUILDINGS / "example.config.json").read_text("utf-8"))
    obj["building"]["elevators"] = obj["building"]["elevators"][1:]
    config = load_config(write(tmp_path, obj))
    reqs = generate(config, TrafficProfile("lunch", 3600, 0.4, 0.4, 0.2, rate_per_min=30))
    assert reqs
    assert check_requests(reqs, config) == []
    assert {r.src for r in reqs} | {r.dst for r in reqs} <= set(range(10, 21)) | {0}


def test_generator_is_deterministic(office: SimulationConfig) -> None:
    p = load_profile(TRAFFIC / "up_peak.json")
    a = generate(office, p, k=0)
    assert a == generate(office, p, k=0)
    assert a != generate(office, p, k=1)
    assert a != generate(office, p.scaled(1.5), k=0)
    assert a != generate(replace(office, seed=office.seed + 1), p, k=0)


def test_generator_stream_is_pinned(office: SimulationConfig) -> None:
    """ADR-0009 stream key `gen:{seed}:{profile}:{load}:{k}`: any change breaks the goldens."""
    reqs = generate(office, load_profile(TRAFFIC / "up_peak.json"))
    assert len(reqs) == 1412
    assert [(r.time_ms, r.src, r.dst) for r in reqs[:3]] == [
        (2207, 0, 9),
        (3006, 0, 2),
        (4401, 0, 17),
    ]
