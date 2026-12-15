"""Parity report (TESTING.md section 4): the same snapshots through the Python reference, the
in-process core, the JSON loopback, the native host and the mock board give the same answers."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from elevsim.cli import EXIT_OK, main
from elevsim.contract import SimulationConfig, load_config, write_requests
from elevsim.gen import generate_uniform
from elevsim.parity import capture, open_target, query, report, to_markdown
from elevsim.traffic import generate, load_profile
from elevsim.transport.mockboard import MockBoard
from tests.helpers import BUILDINGS, REPO
from tests.parity.golden import reference_answer

Msg = dict[str, Any]


class ReferenceTarget:
    """tests/reference behind the Transport interface (src/ may not import it)."""

    def __init__(self) -> None:
        self._configure: Msg = {}

    def call(self, msg: Msg, timeout_ms: int) -> Msg:
        if msg["type"] == "hello":
            return {"v": 1, "type": "hello_ok", "seq": 0}
        if msg["type"] == "configure":
            self._configure = msg
            return {"v": 1, "type": "configure_ok", "seq": msg["seq"]}
        answer = reference_answer(self._configure, msg)
        response = {
            "request_id": msg["request"]["request_id"],
            "elevator_id": answer["elevator_id"],
        }
        return {
            "type": "allocation",
            "seq": msg["seq"],
            "response": response,
            "costs_ms": answer["costs_ms"],
        }

    def close(self) -> None:
        pass


@pytest.fixture(scope="module")
def captured() -> tuple[Msg, list[Msg]]:
    office = load_config(BUILDINGS / "office_21f_6c.json")
    profile = load_profile(REPO / "configs" / "traffic" / "lunch.json")
    reqs = generate(office, replace(profile, duration_s=300).scaled(2.0))
    return capture(office, reqs, "marginal_cost")


def schema_check(rep: Msg) -> None:
    schema = json.loads((REPO / "schemas" / "summary.schema.json").read_text("utf-8"))
    Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/Parity"}).validate(rep)


def test_capture_takes_every_call_with_its_snapshot(captured: tuple[Msg, list[Msg]]) -> None:
    configure, msgs = captured
    assert configure["type"] == "configure" and len(configure["cars"]) == 6
    assert len(msgs) >= 150
    assert [m["seq"] for m in msgs] == list(range(2, len(msgs) + 2))
    assert any(any(car[6] or car[7] for car in m["cars"]) for m in msgs), "busy snapshots"


def test_all_targets_agree_with_the_reference(captured: tuple[Msg, list[Msg]]) -> None:
    configure, msgs = captured
    runs = [query("reference", ReferenceTarget(), configure, msgs, 10_000)]
    for name in ("local", "loopback", "host", "mock"):
        target = open_target(name)
        runs.append(query(name, target, configure, msgs, 10_000))
        target.close()
    rep = report("lunch_x2", "marginal_cost", msgs, runs)
    schema_check(rep)
    assert rep["passed"], rep["first_mismatches"]
    assert [t["target"] for t in rep["targets"]] == [
        "reference",
        "local",
        "loopback",
        "host",
        "mock",
    ]
    assert all(t["answered"] == len(msgs) and t["mismatches"] == 0 for t in rep["targets"])
    mock = rep["targets"][-1]
    assert mock["compute_us"] is not None and mock["rtt_ms"]["max"] >= mock["rtt_ms"]["median"]


def test_mismatches_and_failures_are_reported(captured: tuple[Msg, list[Msg]]) -> None:
    configure, msgs = captured
    msgs = msgs[:40]
    board = MockBoard()

    def tamper(msg: Msg, reply: Msg) -> list[Msg]:
        if reply.get("type") == "allocation" and msg["seq"] % 5 == 0:
            reply["costs_ms"] = [None] * len(reply["costs_ms"])
        if msg.get("seq") == 7:
            return []
        return [reply]

    board.tamper = tamper
    target = open_target(f"tcp:127.0.0.1:{board.port}")
    runs = [query("local", open_target("local"), configure, msgs, 2000)]
    runs.append(query("bad", target, configure, msgs, 100))
    target.close()
    board.close()
    rep = report("x", "marginal_cost", msgs, runs)
    schema_check(rep)
    bad = rep["targets"][1]
    assert not rep["passed"]
    assert bad["failures"] == [{"reason": "timeout", "count": 1}]
    assert bad["mismatches"] == 8  # seq 5, 10, ..., 40 within 2..41
    assert len(rep["first_mismatches"]) == 5
    md = to_markdown(rep)
    assert "**FAIL**" in md and "| `bad` | 39 | 8 | timeout 1 |" in md
    assert "First 5 mismatches" in md


def test_unreachable_target_counts_every_request(captured: tuple[Msg, list[Msg]]) -> None:
    configure, msgs = captured
    run = query("gone", open_target("tcp:127.0.0.1:1", 300), configure, msgs[:3], 300)
    assert dict(run.failures) == {"not_configured": 3}


def test_parity_cli(tmp_path: Path, example_config: SimulationConfig) -> None:
    req = tmp_path / "small.csv"
    write_requests(req, generate_uniform(example_config, 30, 60))
    argv = ["parity", "--config", str(BUILDINGS / "example.config.json"), "--requests", str(req)]
    assert (
        main([*argv, "--targets", "local,loopback,mock", "--out", str(tmp_path / "p")]) == EXIT_OK
    )
    rep = json.loads((tmp_path / "p" / "small__marginal_cost.json").read_text("utf-8"))
    assert rep["passed"] and rep["compared"] >= 30
    assert (tmp_path / "p" / "small__marginal_cost.md").read_text("utf-8").count("| `") == 3
