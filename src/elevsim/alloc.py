"""Allocator interface (DESIGN.md section 5): the simulator cannot tell implementations apart."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Protocol

from elevsim import corelib
from elevsim.carmodel import MODE_OUT, CarSnapshot, CarStatic
from elevsim.contract import Request, format_ms
from elevsim.provenance import core_hash
from elevsim.transport import Transport, TransportError, TransportTimeoutError, open_transport


@dataclass(frozen=True)
class Decision:
    car_idx: int
    source: str = "local"
    candidates: list[dict[str, Any]] = field(default_factory=list)
    capacity_relaxed: bool = False
    costs_ms: list[int | None] = field(default_factory=list)
    fallback_reason: str | None = None
    remote_choice: str | None = None
    link: list[dict[str, Any]] = field(default_factory=list)  # trace records of this call


class Allocator(Protocol):
    name: str

    def allocate(
        self, request: Request, snapshots: Sequence[CarSnapshot], now_ms: int
    ) -> Decision: ...


class RoundRobin:
    """FCFS baseline: the next eligible car after the previous choice (ADR-0005)."""

    name = "round_robin"

    def __init__(self, cars: Sequence[CarStatic]) -> None:
        self._cars = list(cars)
        self._last = -1

    def allocate(self, request: Request, snapshots: Sequence[CarSnapshot], now_ms: int) -> Decision:
        m = len(self._cars)
        serving = []
        for k in range(1, m + 1):
            i = (self._last + k) % m
            if self._cars[i].serves_both(request.src, request.dst):
                if snapshots[i].mode != MODE_OUT:
                    self._last = i
                    return Decision(i)
                serving.append(i)
        if serving:  # every serving car is out of service: the one back first (ADR-0010)
            return Decision(min(serving, key=lambda i: (snapshots[i].t_ms, i)))
        raise ValueError(f"no elevator serves both {request.src} and {request.dst}")


def allocate_msg(
    request: Request, snapshots: Sequence[CarSnapshot], now_ms: int, strategy: str, seq: int
) -> dict[str, Any]:
    """The protocol `allocate` message (ADR-0011): the same bytes the board receives."""
    return {
        "v": 1,
        "type": "allocate",
        "seq": seq,
        "config_id": "local",
        "now_ms": now_ms,
        "strategy": strategy,
        "request": {
            "request_id": request.request_id,
            "time_s": float(format_ms(request.time_ms)),
            "src": request.src,
            "dst": request.dst,
        },
        "cars": [s.to_list() for s in snapshots],
    }


class LocalAllocator:
    """A core strategy run in process through the same protocol handler the board runs."""

    def __init__(self, strategy: str, cars: Sequence[CarStatic]) -> None:
        self.name = strategy
        self._cars = list(cars)
        self._session = corelib.load().session()
        self._seq = 0
        reply = self._session.handle(
            {
                "v": 1,
                "type": "configure",
                "seq": 0,
                "config_id": "local",
                "cars": [c.to_config() for c in self._cars],
            }
        )
        if reply["type"] != "configure_ok":
            raise ValueError(f"core rejected the cars: {reply}")

    def allocate(self, request: Request, snapshots: Sequence[CarSnapshot], now_ms: int) -> Decision:
        self._seq += 1
        msg = allocate_msg(request, snapshots, now_ms, self.name, self._seq)
        msg["explain"] = True
        reply = self._session.handle(msg)
        if reply["type"] != "allocation":
            raise ValueError(f"core could not allocate {request.request_id}: {reply}")
        chosen = reply["response"]["elevator_id"]
        idx = next(i for i, c in enumerate(self._cars) if c.eid == chosen)
        return Decision(
            idx, "local", reply["candidates"], reply["capacity_relaxed"], reply["costs_ms"]
        )


@dataclass(frozen=True)
class LinkConfig:
    """run-config.schema.json#/$defs/Remote (ADR-0012)."""

    uri: str
    connect_timeout_ms: int = 2000
    timeout_ms: int = 500
    retries: int = 1
    breaker_failures: int = 3
    breaker_cooldown_requests: int = 50


@dataclass
class LinkStats:
    remote_answers: int = 0
    fallbacks: Counter[str] = field(default_factory=Counter)
    parity_compared: int = 0
    parity_mismatches: int = 0
    rtt_ms: list[float] = field(default_factory=list)
    core_hash_match: bool | None = None


class LinkFailedError(Exception):
    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason, self.detail = reason, detail


class RemoteAllocator:
    """The board decides; any link failure hands that request to the local core (ADR-0012).
    The local decision is always computed too, so every remote run is a parity check. The
    simulated clock does not move during a call, so latency never changes the results."""

    CONFIG_ID = "run"

    def __init__(
        self, strategy: str, cars: Sequence[CarStatic], transport: Transport, link: LinkConfig
    ) -> None:
        self.name = strategy
        self.stats = LinkStats()
        self._cars = list(cars)
        self._local = LocalAllocator(strategy, cars)
        self._transport = transport
        self._link = link
        self._seq = 0
        self._configured = False
        self._failures = 0
        self._cooldown = 0
        self._breaker_open = False

    def allocate(self, request: Request, snapshots: Sequence[CarSnapshot], now_ms: int) -> Decision:
        local = self._local.allocate(request, snapshots, now_ms)
        log: list[dict[str, Any]] = []

        def event(name: str, detail: str = "") -> None:
            rec = {"type": "link", "t_ms": now_ms, "event": name, "request_id": request.request_id}
            log.append(rec | ({"detail": detail} if detail else {}))

        if self._cooldown > 0:
            self._cooldown -= 1
            return self._fallback(local, "breaker_open", None, log)
        try:
            reply = self._allocate_remote(request, snapshots, now_ms, event)
        except LinkFailedError as f:
            event("error_reply" if f.reason == "too_large" else f.reason, f.detail)
            self._failures += 1
            if self._failures >= self._link.breaker_failures:
                self._failures, self._breaker_open = 0, True
                self._cooldown = self._link.breaker_cooldown_requests
                event("breaker_open")
            return self._fallback(local, f.reason, None, log)
        self._failures = 0
        if self._breaker_open:
            self._breaker_open = False
            event("breaker_closed")
        chosen = reply["response"]["elevator_id"]
        idx = next((i for i, c in enumerate(self._cars) if c.eid == chosen), None)
        self.stats.parity_compared += 1
        if idx is None or not self._cars[idx].serves_both(request.src, request.dst):
            self.stats.parity_mismatches += 1
            event("invalid_answer", f"{chosen} cannot serve {request.src} -> {request.dst}")
            return self._fallback(local, "invalid_answer", str(chosen), log)
        if idx != local.car_idx or reply["costs_ms"] != local.costs_ms:
            self.stats.parity_mismatches += 1
            event("mismatch", f"board {chosen}, local {self._cars[local.car_idx].eid}")
        self.stats.remote_answers += 1
        return Decision(
            idx, "remote", local.candidates, bool(reply.get("capacity_relaxed", False)),
            reply["costs_ms"], link=log,
        )  # fmt: skip

    def _fallback(
        self, local: Decision, reason: str, remote_choice: str | None, log: list[dict[str, Any]]
    ) -> Decision:
        self.stats.fallbacks[reason] += 1
        return replace(
            local, source="fallback", fallback_reason=reason, remote_choice=remote_choice, link=log
        )

    def _call(self, msg: dict[str, Any]) -> dict[str, Any]:
        """One message with retries on timeout (same seq); a late reply to a try is stale."""
        for attempt in range(self._link.retries + 1):
            started = time.perf_counter()
            try:
                reply = self._transport.call(msg, self._link.timeout_ms)
            except TransportTimeoutError:
                if attempt == self._link.retries:
                    raise LinkFailedError("timeout", f"{self._link.timeout_ms} ms") from None
                continue
            except TransportError as exc:
                raise LinkFailedError("disconnected", str(exc)) from None
            self.stats.rtt_ms.append((time.perf_counter() - started) * 1000)
            return reply
        raise AssertionError("unreachable")

    def _next(self, msg: dict[str, Any]) -> dict[str, Any]:
        self._seq += 1
        return {"v": 1, **msg, "seq": self._seq}

    def _configure(self, event: Any) -> None:
        hello = self._call(self._next({"type": "hello"}))
        if hello.get("type") != "hello_ok":
            raise LinkFailedError("error_reply", f"hello: {hello}")
        self.stats.core_hash_match = hello.get("core_hash") == core_hash()
        event("connected", "" if self.stats.core_hash_match else "core_hash differs from core/")
        cars = [c.to_config() for c in self._cars]
        msg = {"type": "configure", "config_id": self.CONFIG_ID, "cars": cars}
        reply = self._call(self._next(msg))
        if reply.get("type") != "configure_ok":
            raise LinkFailedError("error_reply", f"configure: {reply}")
        self._configured = True
        event("configured")

    def _allocate_remote(
        self, request: Request, snapshots: Sequence[CarSnapshot], now_ms: int, event: Any
    ) -> dict[str, Any]:
        if not self._configured:
            self._configure(event)
        msg = allocate_msg(request, snapshots, now_ms, self.name, 0)
        msg["config_id"] = self.CONFIG_ID
        reply = self._call(self._next(msg))
        if reply.get("type") == "error" and reply.get("code") == "unknown_config":
            self._configure(event)  # the board rebooted: configure again and retry once
            reply = self._call(self._next(msg))
        if reply.get("type") == "error":
            reason = "too_large" if reply.get("code") == "too_large" else "error_reply"
            raise LinkFailedError(reason, f"{reply.get('code')}: {reply.get('detail', '')}")
        if (
            reply.get("type") != "allocation"
            or not isinstance(reply.get("response"), dict)
            or not isinstance(reply.get("costs_ms"), list)
        ):
            raise LinkFailedError("invalid_answer", f"unexpected reply {reply.get('type')!r}")
        return reply

    def close(self) -> None:
        self._transport.close()


CORE_STRATEGIES = ("marginal_cost", "selfish", "no_capacity_filter", "look_eta", "nearest_car")
STRATEGIES = (*CORE_STRATEGIES, "round_robin")


def make_allocator(
    name: str, cars: Sequence[CarStatic], link: LinkConfig | None = None
) -> Allocator:
    if name == "round_robin":
        if link is not None:
            raise ValueError("round_robin runs on the PC only; the board runs the core strategies")
        return RoundRobin(cars)
    if name not in CORE_STRATEGIES:
        raise ValueError(f"unknown strategy {name!r}; available: {', '.join(STRATEGIES)}")
    if link is None:
        return LocalAllocator(name, cars)
    return RemoteAllocator(name, cars, open_transport(link.uri, link.connect_timeout_ms), link)
