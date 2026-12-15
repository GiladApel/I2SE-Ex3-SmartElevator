"""The remote path (ADR-0012): TCP and serial transports, the mock board, and RemoteAllocator's
timeouts, retry, circuit breaker and fallback (TESTING.md section 5). Whatever the link does,
the simulation's output must equal the PC-only run."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from elevsim.alloc import LinkConfig, RemoteAllocator, make_allocator
from elevsim.cli import EXIT_BAD_INPUT, EXIT_OK, main
from elevsim.contract import OutputRow, Request, SimulationConfig, write_requests
from elevsim.gen import generate_uniform
from elevsim.provenance import core_hash
from elevsim.sim.engine import RunResult, Simulator, build_cars
from elevsim.transport import (
    LoopbackTransport,
    SerialTransport,
    SubprocessTransport,
    TcpTransport,
    TransportError,
    TransportTimeoutError,
    open_transport,
)
from elevsim.transport.mockboard import MockBoard
from tests.helpers import BUILDINGS, REPO, protocol_validator

Msg = dict[str, Any]
FAST = LinkConfig(uri="mock", timeout_ms=200, breaker_cooldown_requests=5)


@pytest.fixture
def board() -> Iterator[MockBoard]:
    b = MockBoard()
    yield b
    b.close()


def tcp(board: MockBoard) -> TcpTransport:
    return TcpTransport("127.0.0.1", board.port)


def hello(seq: int = 1) -> Msg:
    return {"v": 1, "type": "hello", "seq": seq}


# --- transports and the mock board ----------------------------------------------------------


def test_mock_board_over_tcp(board: MockBoard) -> None:
    t = tcp(board)
    reply = t.call(hello(), 2000)
    assert reply == {
        "v": 1,
        "type": "hello_ok",
        "seq": 1,
        "proto": 1,
        "core_hash": core_hash(),
    }
    t.close()


def test_stale_reply_is_dropped(board: MockBoard) -> None:
    board.tamper = lambda msg, reply: [{**reply, "seq": reply["seq"] - 1}, reply]
    t = tcp(board)
    assert t.call(hello(7), 2000)["seq"] == 7
    t.close()


def test_silent_board_times_out(board: MockBoard) -> None:
    board.tamper = lambda msg, reply: []
    t = tcp(board)
    started = time.perf_counter()
    with pytest.raises(TransportTimeoutError):
        t.call(hello(), 100)
    assert time.perf_counter() - started < 1.5
    t.close()


def test_killed_board_is_a_disconnect(board: MockBoard) -> None:
    t = tcp(board)
    assert t.call(hello(), 2000)["type"] == "hello_ok"
    board.close()
    with pytest.raises(TransportError) as exc:
        t.call(hello(2), 2000)
    assert not isinstance(exc.value, TransportTimeoutError)
    t.close()


def test_oversized_line_gets_too_large(board: MockBoard) -> None:
    t = tcp(board)
    big = {"v": 1, "type": "hello", "seq": 0, "pad": "x" * 40_000}
    assert t.call(big, 2000) == {
        "v": 1,
        "type": "error",
        "seq": 0,
        "code": "too_large",
        "detail": "message exceeds 32 KiB",
    }
    t.close()


def test_serial_framing_over_a_loop_port() -> None:
    t = SerialTransport("loop://")
    assert t.call(hello(3), 500) == hello(3)  # the loop port echoes the line back
    t.close()


@pytest.mark.parametrize(
    ("uri", "kind"),
    [
        ("loopback", LoopbackTransport),
        ("host", SubprocessTransport),
        ("mock", TcpTransport),
        ("serial:loop://", SerialTransport),
    ],
)
def test_open_transport(uri: str, kind: type) -> None:
    t = open_transport(uri, 2000)
    assert isinstance(t, kind)
    if uri != "serial:loop://":
        assert t.call(hello(), 5000)["type"] == "hello_ok"
    t.close()


def test_open_transport_tcp(board: MockBoard) -> None:
    t = open_transport(f"tcp:127.0.0.1:{board.port}", 2000)
    assert t.call(hello(), 2000)["type"] == "hello_ok"
    t.close()


@pytest.mark.parametrize("uri", ["", "udp:x", "tcp:", "mock:port"])
def test_bad_uris_are_rejected(uri: str) -> None:
    with pytest.raises(ValueError, match="remote URI"):
        open_transport(uri, 100)


def test_unreachable_tcp_board_is_a_transport_error() -> None:
    with pytest.raises(TransportError):
        TcpTransport("127.0.0.1", 1, connect_timeout_ms=500).call(hello(), 500)


# --- RemoteAllocator inside the simulation ----------------------------------------------------


@pytest.fixture
def requests_60(example_config: SimulationConfig) -> list[Request]:
    return generate_uniform(example_config, 60, 120)


def simulate(
    config: SimulationConfig, reqs: list[Request], allocator_of: Callable[..., Any]
) -> RunResult:
    cars = build_cars(config)
    return Simulator(config, cars, allocator_of(cars)).run(reqs)


def local_rows(config: SimulationConfig, reqs: list[Request]) -> list[OutputRow]:
    return simulate(config, reqs, lambda cars: make_allocator("marginal_cost", cars)).rows


def remote_run(
    config: SimulationConfig, reqs: list[Request], board: MockBoard, link: LinkConfig = FAST
) -> tuple[RunResult, RemoteAllocator]:
    made: list[RemoteAllocator] = []

    def factory(cars: Any) -> RemoteAllocator:
        made.append(RemoteAllocator("marginal_cost", cars, tcp(board), link))
        return made[0]

    result = simulate(config, reqs, factory)
    return result, made[0]


def link_events(result: RunResult) -> list[str]:
    return [r["event"] for r in result.trace if r["type"] == "link"]


def test_clean_link_serves_every_request_with_identical_output(
    example_config: SimulationConfig, requests_60: list[Request], board: MockBoard
) -> None:
    result, ra = remote_run(example_config, requests_60, board)
    calls = result.passengers + result.retries
    assert result.rows == local_rows(example_config, requests_60)
    assert ra.stats.remote_answers == ra.stats.parity_compared == calls
    assert ra.stats.parity_mismatches == 0
    assert dict(ra.stats.fallbacks) == {}
    assert link_events(result)[:2] == ["connected", "configured"]
    sources = {r["source"] for r in result.trace if r["type"] == "decision"}
    assert sources == {"remote"}


def test_timeout_on_every_tenth_call_falls_back(
    example_config: SimulationConfig, requests_60: list[Request], board: MockBoard
) -> None:
    seen: set[int] = set()
    lost: set[int] = set()

    def slow(msg: Msg, reply: Msg) -> list[Msg]:
        seq = msg.get("seq", 0)
        first_try = msg.get("type") == "allocate" and seq not in seen
        seen.add(seq)
        if first_try and seq % 10 == 0:
            lost.add(seq)
            time.sleep(0.5)  # past both 200 ms tries
        elif first_try and seq % 10 == 5:
            time.sleep(0.3)  # past the first try only: the retry (same seq) gets this reply
        return [reply]

    board.tamper = slow
    result, ra = remote_run(example_config, requests_60, board)
    assert result.rows == local_rows(example_config, requests_60)
    assert ra.stats.fallbacks["timeout"] == len(lost) >= 5
    assert dict(ra.stats.fallbacks) == {"timeout": len(lost)}
    decisions = [r for r in result.trace if r["type"] == "decision"]
    assert sum(d.get("fallback_reason") == "timeout" for d in decisions) == len(lost)
    assert {d["source"] for d in decisions} == {"remote", "fallback"}


def test_killed_board_opens_the_breaker_and_the_run_completes(
    example_config: SimulationConfig, requests_60: list[Request], board: MockBoard
) -> None:
    answered = 0

    def die_after_ten(msg: Msg, reply: Msg) -> list[Msg]:
        nonlocal answered
        if msg.get("type") == "allocate":
            answered += 1
            if answered == 10:
                threading.Thread(target=board.close).start()
                return []
        return [reply]

    board.tamper = die_after_ten
    result, ra = remote_run(example_config, requests_60, board)
    assert result.drained
    assert result.rows == local_rows(example_config, requests_60)
    assert ra.stats.remote_answers == 9
    assert ra.stats.fallbacks["breaker_open"] > 0
    assert "breaker_open" in link_events(result)


def test_breaker_closes_after_a_successful_probe(
    example_config: SimulationConfig, requests_60: list[Request], board: MockBoard
) -> None:
    allocations = 0

    def outage(msg: Msg, reply: Msg) -> list[Msg]:
        nonlocal allocations
        if msg.get("type") != "allocate":
            return [reply]
        allocations += 1
        return [] if 5 <= allocations < 11 else [reply]  # 3 requests x 2 tries

    board.tamper = outage
    link = LinkConfig(uri="mock", timeout_ms=50, breaker_cooldown_requests=5)
    result, ra = remote_run(example_config, requests_60, board, link)
    events = link_events(result)
    assert events.count("breaker_open") == 1
    assert events.index("breaker_closed") > events.index("breaker_open")
    assert ra.stats.fallbacks["timeout"] == 3
    assert ra.stats.fallbacks["breaker_open"] == 5
    assert result.rows == local_rows(example_config, requests_60)


def test_invalid_answer_is_rejected(
    example_config: SimulationConfig, requests_60: list[Request], board: MockBoard
) -> None:
    e2 = {0, *range(10, 21)}

    def wrong_car(msg: Msg, reply: Msg) -> list[Msg]:
        req = msg.get("request", {})
        if reply.get("type") == "allocation" and not {req["src"], req["dst"]} <= e2:
            reply["response"]["elevator_id"] = "E2"
        return [reply]

    board.tamper = wrong_car
    result, ra = remote_run(example_config, requests_60, board)
    invalid = ra.stats.fallbacks["invalid_answer"]
    assert invalid > 0
    assert ra.stats.parity_mismatches >= invalid
    assert result.rows == local_rows(example_config, requests_60)
    bad = [r for r in result.trace if r.get("fallback_reason") == "invalid_answer"]
    assert bad[0]["remote_choice"] == "E2"


def test_error_reply_falls_back(
    example_config: SimulationConfig, requests_60: list[Request], board: MockBoard
) -> None:
    def internal(msg: Msg, reply: Msg) -> list[Msg]:
        if msg.get("type") == "allocate" and msg["seq"] == 5:
            return [{"v": 1, "type": "error", "seq": 5, "code": "internal", "detail": "x"}]
        return [reply]

    board.tamper = internal
    result, ra = remote_run(example_config, requests_60, board)
    assert dict(ra.stats.fallbacks) == {"error_reply": 1}
    assert result.rows == local_rows(example_config, requests_60)


def test_board_reboot_triggers_a_reconfigure(
    example_config: SimulationConfig, requests_60: list[Request], board: MockBoard
) -> None:
    allocations = 0

    def reboot(msg: Msg, reply: Msg) -> list[Msg]:
        nonlocal allocations
        if msg.get("type") == "allocate":
            allocations += 1
            if allocations == 20:
                board.reboot()
        return [reply]

    board.tamper = reboot
    result, ra = remote_run(example_config, requests_60, board)
    assert link_events(result).count("configured") == 2
    assert dict(ra.stats.fallbacks) == {}
    assert result.rows == local_rows(example_config, requests_60)


def test_parity_mismatch_is_counted_but_the_board_decides(
    example_config: SimulationConfig, requests_60: list[Request], board: MockBoard
) -> None:
    def other_costs(msg: Msg, reply: Msg) -> list[Msg]:
        if reply.get("type") == "allocation" and msg["seq"] == 4:
            reply["costs_ms"] = [c + 1 if c is not None else c for c in reply["costs_ms"]]
        return [reply]

    board.tamper = other_costs
    result, ra = remote_run(example_config, requests_60, board)
    assert ra.stats.parity_mismatches == 1
    assert "mismatch" in link_events(result)
    assert dict(ra.stats.fallbacks) == {}


def test_every_message_on_the_wire_is_schema_valid(
    example_config: SimulationConfig, requests_60: list[Request], board: MockBoard
) -> None:
    seen: list[Msg] = []

    def record(msg: Msg, reply: Msg) -> list[Msg]:
        seen.extend((msg, reply))
        return [reply]

    board.tamper = record
    remote_run(example_config, requests_60, board)
    assert len(seen) > 100
    for m in seen:
        protocol_validator().validate(m)


def test_round_robin_cannot_run_remotely(example_config: SimulationConfig) -> None:
    with pytest.raises(ValueError, match="round_robin"):
        make_allocator("round_robin", build_cars(example_config), LinkConfig(uri="loopback"))


# --- CLI ---------------------------------------------------------------------------------------


def test_simulate_remote_mock_matches_pc_only(tmp_path: Path) -> None:
    config = str(BUILDINGS / "example.config.json")
    req = tmp_path / "r.csv"
    assert main(["generate", "--config", config, "--n", "40", "--out", str(req)]) == EXIT_OK
    base = ["simulate", "--config", config, "--requests", str(req)]
    assert main([*base, "--out", str(tmp_path / "pc")]) == EXIT_OK
    assert main([*base, "--remote", "mock", "--out", str(tmp_path / "hil")]) == EXIT_OK
    pc, hil = tmp_path / "pc", tmp_path / "hil"
    assert (pc / "output.csv").read_bytes() == (hil / "output.csv").read_bytes()
    summary = json.loads((hil / "summary.json").read_text("utf-8"))
    schema = json.loads((REPO / "schemas" / "summary.schema.json").read_text("utf-8"))
    Draft202012Validator(schema).validate(summary)
    assert summary["link"]["uri"] == "mock"
    assert summary["link"]["remote_answers"] == summary["counts"]["requests_total"]
    assert summary["link"]["parity_mismatches"] == 0
    assert summary["env"]["link_rtt_ms"]["max"] >= summary["env"]["link_rtt_ms"]["median"]
    assert "link" not in json.loads((pc / "summary.json").read_text("utf-8"))


def test_simulate_remote_from_a_run_config(tmp_path: Path) -> None:
    req = tmp_path / "r.csv"
    config = BUILDINGS / "example.config.json"
    write_requests(req, [Request("R1", 0, 0, 5)])
    run = {
        "run_config_version": 1,
        "name": "hil",
        "contract_config": str(config),
        "requests": str(req),
        "strategy": "marginal_cost",
        "remote": {"uri": "loopback", "timeout_ms": 1000},
        "output_dir": str(tmp_path / "o"),
    }
    path = tmp_path / "run.json"
    path.write_text(json.dumps(run), encoding="utf-8")
    assert main(["simulate", "--run", str(path)]) == EXIT_OK
    summary = json.loads((tmp_path / "o" / "summary.json").read_text("utf-8"))
    assert summary["link"]["uri"] == "loopback"


def test_simulate_rejects_a_bad_remote(tmp_path: Path) -> None:
    config = str(BUILDINGS / "example.config.json")
    req = tmp_path / "r.csv"
    write_requests(req, [Request("R1", 0, 0, 5)])
    argv = ["simulate", "--config", config, "--requests", str(req), "--out", str(tmp_path / "o")]
    assert main([*argv, "--remote", "udp:x"]) == EXIT_BAD_INPUT
    assert main([*argv, "--remote", "mock", "--strategy", "round_robin"]) == EXIT_BAD_INPUT


def test_board_ping(board: MockBoard, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["board", "ping", f"tcp:127.0.0.1:{board.port}"]) == EXIT_OK
    out = capsys.readouterr().out
    assert core_hash() in out
    assert "core_hash matches" in out
