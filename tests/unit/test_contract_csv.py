"""requests.csv and output.csv: exact headers, sort rule, rule 6, round trips."""

from __future__ import annotations

from pathlib import Path

import pytest

from elevsim.contract import (
    ContractError,
    OutputRow,
    Request,
    SimulationConfig,
    format_output,
    read_output,
    read_requests,
    write_output,
    write_requests,
)


def write(tmp_path: Path, text: str, name: str = "requests.csv") -> Path:
    p = tmp_path / name
    p.write_bytes(text.encode("utf-8"))
    return p


def test_contract_example_requests(tmp_path: Path, example_config: SimulationConfig) -> None:
    p = write(tmp_path, "request_id,time_s,src,dst\nR1,3.10,0,7\nR2,9.85,0,12\n")
    assert read_requests(p, example_config) == [
        Request("R1", 3100, 0, 7),
        Request("R2", 9850, 0, 12),
    ]


def test_requests_round_trip(tmp_path: Path, example_config: SimulationConfig) -> None:
    reqs = [Request("R1", 0, 0, 7), Request("R10", 5, 3, -2), Request("R2", 5, 12, 0)]
    p = tmp_path / "r.csv"
    write_requests(p, reqs)
    assert (
        p.read_bytes()
        == b"request_id,time_s,src,dst\nR1,0.000,0,7\nR10,0.005,3,-2\nR2,0.005,12,0\n"
    )
    assert read_requests(p, example_config) == reqs


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("id,time_s,src,dst\nR1,1,0,7\n", "header"),
        ("request_id,time_s,src,dst\nR1,1,0\n", "columns"),
        ("request_id,time_s,src,dst\nR1,5,0,7\nR2,1,0,7\n", "sorted"),
        ("request_id,time_s,src,dst\nR2,1,0,7\nR1,1,0,7\n", "sorted"),
        ("request_id,time_s,src,dst\nR1,1,0,7\nR1,2,0,7\n", "duplicate"),
        ("request_id,time_s,src,dst\nR1,1,3,3\n", "rule 6"),
        ("request_id,time_s,src,dst\nR1,1,0,99\n", "rule 6"),
        ("request_id,time_s,src,dst\nR1-retry1,1,0,7\n", "reserved"),
        ("request_id,time_s,src,dst\nR1,1,zero,7\n", "integer"),
        ("", "header"),
    ],
)
def test_requests_rejected(
    tmp_path: Path, example_config: SimulationConfig, text: str, fragment: str
) -> None:
    with pytest.raises(ContractError) as info:
        read_requests(write(tmp_path, text), example_config)
    assert fragment in str(info.value)


def test_rule6_needs_a_car_serving_both(tmp_path: Path, example_config: SimulationConfig) -> None:
    # Floor 5 is served only by E1, floor 15 by both: a 5 -> 15 trip is servable (E1).
    ok = write(tmp_path, "request_id,time_s,src,dst\nR1,1,5,15\n")
    assert len(read_requests(ok, example_config)) == 1


def test_output_round_trip(tmp_path: Path) -> None:
    rows = [
        OutputRow("R1", 3100, 0, 7, "E1", "ASSIGN", 0),
        OutputRow("R1", 5100, 0, 7, "E1", "PICKUP", 0),
        OutputRow("R1", 22217, 0, 7, "E1", "DROPOFF", 7),
    ]
    p = tmp_path / "output.csv"
    write_output(p, rows)
    assert p.read_bytes() == format_output(rows).encode("utf-8")
    assert b"\r" not in p.read_bytes()
    assert read_output(p) == rows


def test_output_rejects_unknown_event(tmp_path: Path) -> None:
    p = write(tmp_path, "request_id,time_s,src,dst,elevator_id,event,floor\nR1,1,0,7,E1,BOARD,0\n")
    with pytest.raises(ContractError, match="event"):
        read_output(p)
