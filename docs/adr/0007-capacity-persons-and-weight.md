# ADR-0007: Capacity from persons and a fixed passenger weight

- Status: Accepted
- Date: 2026-12-15

## Context
Each car has `max_persons` and `max_weight_kg` [CONTRACT], but the contract does not give passenger weight.

## Options
1. Count persons only.
2. Use a fixed weight per passenger, set in our run config.
3. Draw a random weight per passenger. This adds randomness the contract does not define.

## Decision
Option 2:
- `effective_capacity = min(max_persons, floor(max_weight_kg / passenger_kg))`.
- `passenger_kg` defaults to 75 in the run config. This is the rated load per person in EN 81-20, and it reproduces the contract example (1000 kg → 13 persons).
- `load_kg` in `ElevatorState` is `persons × passenger_kg`.

## Consequences
- Capacity is a deterministic integer, so the capacity filter (ADR-0005) can predict it exactly. With `marginal_cost`, a car never arrives full unless the filter was relaxed.
- Weight-heavy what-if scenarios need only a run-config change.
