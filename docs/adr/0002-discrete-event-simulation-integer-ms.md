# ADR-0002: Discrete-event simulation on an integer-millisecond clock

- Status: Accepted
- Date: 2026-12-15

## Context
- We need exact stop times for `output.csv`, outputs that are identical byte for byte, and thousands of paired runs in seconds.
- The motion model is a trapezoid/triangle profile [CONTRACT].
- Contract times are decimal seconds.

## Options
1. **Fixed time step** (`dt`). Easy to write. Event times are only as exact as `dt`, long idle periods are slow, and results depend on `dt`.
2. **Discrete-event simulation (DES) with float seconds.** Exact up to float rounding, but float sums drift and output formatting can differ in the last digit.
3. **DES with integer milliseconds.** Every time is an `int` in ms, and motion is precomputed per car into tables.

## Decision
Option 3.
- **Event queue:** a heap of events keyed by `(t_ms, phase, order, seq)`. The tie order is in ADR-0009. A per-car generation counter cancels stale events (after a retarget or an extended dwell).
- **Motion tables:** `elevsim.motion` builds, for each car and each floor distance d:
  - `travel_ms[d]`: rest-to-rest travel time.
  - `brake_ms[d]`: the time after departure at which braking for d starts.

  They are computed once, in floats, and rounded half-up to whole ms.
- **Input times:** decimal strings are parsed exactly with `decimal` into ms. Values finer than 1 ms are rounded half-up, and the loader warns.
- **Output times:** written from integers as `s.mmm`. CSV lines end in `\n`.

## Consequences
- Event times are exact with respect to the tables. Run cost is proportional to the number of events, not to simulated time.
- The core and the board only do integer lookups.
- Output resolution is 1 ms. A request time with more than 3 decimals is echoed rounded in its ASSIGN row (documented; open question 4 for the lecturer).
- The planning spike reproduced the contract example (3.10 / 5.10 / 22.22) with this model.
