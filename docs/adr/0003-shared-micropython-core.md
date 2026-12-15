# ADR-0003: One core for CPython and MicroPython (Option A); Option B trigger

- Status: Accepted, to be confirmed by the C2 spike
- Date: 2026-12-15

## Context
- The PC and the ESP32 must make identical decisions for the same input, and the proof must be an automated test [DECISION]. Two hand-written implementations would drift apart.
- The ESP32 port of MicroPython builds with `MICROPY_FLOAT_IMPL_FLOAT`. We infer from the name that floats are single precision; C2 confirms it.
- The MicroPython docs do not promise dict insertion order and list no `typing` module.

## Options
- **A.** One pure Python module set, `elevcore`, written in a MicroPython-compatible subset. CPython runs it on the PC and MicroPython on the board.
- **B.** Python on the PC and C++ (PlatformIO / Arduino-ESP32) on the board. The PC generates golden vectors and the board checks them.

## Decision
Option A. The subset rules below are enforced by an AST test:

| Allowed | Forbidden |
|---|---|
| `int`, `str`, `list`, `tuple`, `dict` (lookup only), `bool`, `None` | float literals, `/` (use `//`), `float()`, `round()`, `math` |
| plain classes with `__init__` | `dataclasses`, `enum`, runtime `typing`, `abc`, reliance on `__slots__` |
| imports within the core | any other import |
| annotations (if C2 confirms MicroPython accepts them) | iteration over a `dict`/`set` (order not guaranteed); f-strings; recursion |

How the pieces fit:
- **Tables:** the PC computes motion and capacity tables (ADR-0002) and sends them to the board at handshake.
- **Type checking:** `mypy --strict` checks the core as ordinary CPython code.
- **If MicroPython rejects annotation syntax:** `scripts/flash` and the parity harness deploy a copy with annotations stripped by `ast`. There is still one source.

**C2 spike:** build the MicroPython Unix port at a pinned tag, run the parity vectors under CPython and MicroPython, and require identical output. The confirmed feature list is recorded here.

**Option B trigger** (any one):
1. The core cannot run unchanged under MicroPython, even with annotations stripped.
2. Board/Wokwi P95 round trip is over 500 ms at benchmark load after optimization.
3. Memory errors remain after compact encoding.

**If triggered:** the board runs C++ ports of `route` and `strategies`. The PC generates golden vectors (`tests/parity/vectors/*.json`), the board checks them, and the parity report compares. The protocol (ADR-0011) does not change.

## Consequences
- Parity is structural. The parity tests prove it: the MicroPython Unix port in CI, then Wokwi, then the real board.
- The core is slightly more verbose: int constants instead of enums, lists instead of dataclasses.
