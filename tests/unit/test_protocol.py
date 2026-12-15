"""C++ protocol handler via the C ABI; every reply is valid against protocol.schema.json."""

from __future__ import annotations

import json
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from elevsim import corelib
from elevsim.contract import SimulationConfig
from elevsim.provenance import core_hash
from elevsim.transport import LoopbackTransport
from tests.helpers import REPO
from tests.parity.capture import allocate_msgs, configure_msg


def _validator() -> Draft202012Validator:
    schemas = {
        name: json.loads((REPO / "schemas" / name).read_text("utf-8"))
        for name in ("protocol.schema.json", "elevator-contract.schema.json", "trace.schema.json")
    }
    registry: Registry[Any] = Registry().with_resources(
        (n, Resource.from_contents(s)) for n, s in schemas.items()
    )
    return Draft202012Validator(schemas["protocol.schema.json"], registry=registry)


VALIDATOR = _validator()


def call(t: LoopbackTransport, msg: dict[str, Any]) -> dict[str, Any]:
    VALIDATOR.validate(msg)
    reply = t.call(msg, 1000)
    VALIDATOR.validate(reply)
    assert reply["seq"] == msg["seq"]
    return reply


def test_library_reports_the_source_hash() -> None:
    assert corelib.load().core_hash() == core_hash()


def test_hello() -> None:
    reply = call(LoopbackTransport(), {"v": 1, "type": "hello", "seq": 3})
    assert reply == {"v": 1, "type": "hello_ok", "seq": 3, "proto": 1, "core_hash": core_hash()}


def test_configure_then_allocate(hand_config: SimulationConfig) -> None:
    t = LoopbackTransport()
    cars, msgs = allocate_msgs(hand_config, 20)
    assert call(t, configure_msg(cars))["type"] == "configure_ok"
    for msg in msgs:
        reply = call(t, msg)
        assert reply["type"] == "allocation"
        assert reply["response"]["request_id"] == msg["request"]["request_id"]
        assert reply["response"]["elevator_id"] in {"A", "B"}


def test_allocate_before_configure_is_unknown_config(hand_config: SimulationConfig) -> None:
    _, msgs = allocate_msgs(hand_config, 1)
    reply = call(LoopbackTransport(), msgs[0])
    assert (reply["type"], reply["code"]) == ("error", "unknown_config")


def test_sessions_are_independent(hand_config: SimulationConfig) -> None:
    cars, msgs = allocate_msgs(hand_config, 1)
    a, b = LoopbackTransport(), LoopbackTransport()
    call(a, configure_msg(cars))
    assert call(a, msgs[0])["type"] == "allocation"
    assert call(b, msgs[0])["code"] == "unknown_config"


@pytest.mark.parametrize(
    "msg",
    [
        {"v": 2, "type": "hello", "seq": 1},
        {"type": "hello", "seq": 1},
        {"v": 1, "type": "reboot", "seq": 1},
        {"v": 1, "type": "configure", "seq": 1, "config_id": "x", "cars": []},
        {"v": 1, "type": "configure", "seq": 1, "config_id": "x", "cars": [{"id": "A"}]},
    ],
)
def test_bad_messages(msg: dict[str, Any]) -> None:
    reply = LoopbackTransport().call(msg, 1000)
    VALIDATOR.validate(reply)
    assert (reply["type"], reply["code"], reply["seq"]) == ("error", "bad_message", 1)


def test_malformed_allocate(hand_config: SimulationConfig) -> None:
    t = LoopbackTransport()
    cars, msgs = allocate_msgs(hand_config, 1)
    call(t, configure_msg(cars))
    assert t.call({**msgs[0], "cars": msgs[0]["cars"][:1]}, 1000)["code"] == "bad_message"
    assert t.call({**msgs[0], "strategy": "psychic"}, 1000)["code"] == "bad_message"


def test_large_reply_buffer_grows() -> None:
    session = corelib.load().session()
    reply = json.loads(session.handle_text('{"v":1,"type":"hello","seq":1}'))
    assert reply["type"] == "hello_ok"
    session.close()
