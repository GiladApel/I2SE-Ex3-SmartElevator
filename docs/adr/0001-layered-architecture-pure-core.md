# ADR-0001: Ports and adapters around a pure shared core

- Status: Accepted
- Date: 2026-12-15

## Context
The same allocation logic must run in the PC simulator and on an ESP32 [SPEC]. It must be testable without hardware, and its output must be deterministic. The course expects clean, layered, tested code [COURSE].

## Options
1. **Pure core plus adapters (ports and adapters).** Domain logic (stop ordering, time prediction, allocation) has no I/O, no clock and no randomness. Adapters wrap it: CSV/JSON I/O, the generator, the simulation engine, transports, CLI and GUI.
2. **Simulator-centric objects.** `Elevator` objects own their own movement and dispatch, and the GUI and I/O call into them.
3. **Separate implementations** for the PC and the board.

## Decision
Option 1, split into two packages:
- `elevcore`: the shared core. It imports nothing and uses no floats.
- `elevsim`: the PC adapters.

Dependencies point inward only: `gui`, `firmware` → `elevsim` → `elevcore` → nothing. An AST test in `tests/arch/` enforces this rule and the MicroPython subset (ADR-0003).

## Consequences
- The core is unit-testable with plain data, and the board runs the same files (ADR-0003).
- The simulator cannot tell local, remote and baseline allocators apart: all of them implement `allocate(request, snapshot) -> Decision`.
- The core gives up some conveniences: no dataclasses, no enums, no typing imports at runtime.
