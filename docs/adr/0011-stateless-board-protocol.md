# ADR-0011: Stateless board, versioned NDJSON protocol

- Status: Accepted
- Date: 2026-12-15

## Context
The PC simulator sends each request to the ESP32, which answers with an allocation [SPEC]. The contract pictures an algorithm that keeps its own model and corrects it with `ElevatorState` reports. Our PC↔board protocol is internal.

## Options
1. **Stateless:** each `allocate` carries a full snapshot of all cars. The board keeps only the static configuration.
2. **Stateful:** the board keeps its own car models and receives `ElevatorState` corrections.

## Decision
Option 1.
- **Framing:** NDJSON in UTF-8, one object per line, at most 32 KiB per line.
- **Envelope:** every message has `v` (protocol version, currently 1), `type` and `seq`. The reply echoes `seq`.

| Request | Reply |
|---|---|
| `hello` | `hello_ok {proto, core_hash}` |
| `configure {config_id, cars:[{id, floors, capacity, door_open_ms, door_close_ms, board_mean_ms, travel_ms, brake_ms}]}` | `configure_ok` |
| `allocate {config_id, now_ms, strategy, request, cars}` | `allocation {response, costs_ms, compute_us}` |

- In `allocate`, `request` is the contract `Request` and `response` is the contract `Response`, both verbatim. `cars` holds compact snapshot arrays.
- On failure the board replies `error {code, detail}`, with `code` ∈ `bad_message | unknown_config | too_large | internal`.
- Schema: `schemas/protocol.schema.json`.

## Consequences
- Messages are idempotent and safe to resend. A board reboot only needs `configure` again, which `unknown_config` triggers.
- Parity is easy to check, because the PC reruns the same input locally.
- Messages are larger: about 1–10 KB, against about 100 B for a stateful design. The 32 KiB cap plus local fallback covers overload.
- The protocol departs from the contract's stateful picture. That is fine for an internal link, and it is open question 8 for the lecturer.
