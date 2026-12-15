# ADR-0013: `ElevatorState` only in the internal trace

- Status: Accepted
- Date: 2026-12-15

## Context
The contract defines `ElevatorState {elevator_id, time_s, floor, queue, persons?, load_kg?}`. While the car moves, `floor` is the last floor passed. The stateless board does not need this message (ADR-0011).

## Decision
The simulator writes one contract-shaped `ElevatorState` into `trace.jsonl` for each car event: depart, arrive, doors opened, dwell done, doors closed, retarget, out-of-service changes.
- `floor` is the last floor passed. At an event this is the departure or arrival floor.
- `queue` lists the planned stop floors in order.
- `persons` and `load_kg` follow ADR-0007.

Tests validate every state against the contract schema. The message is never sent on the wire.

## Consequences
- The GUI, and anyone else, can read car states in the class format.
- The contract message is exercised and validated even though our link does not need it.
