# ADR-0010: Car out of service

- Status: Accepted
- Date: 2026-12-15

## Context
Failure scenarios are required [DECISION]. Outage windows live in our run config, never in the contract. The contract says allocation is final.

## Options
1. **Soft outage:** the car takes no new calls but still serves everyone already assigned.
2. **Hard outage:** the car stops at its next committed stop, everyone gets out, and waiting passengers call again.
3. **Reassignment** of waiting passengers to other cars. This would violate "allocation is final".

## Decision
Option 2.
- **At `start_s`:**
  - The car stops taking allocations.
  - It completes its committed segment (its current target) and opens its doors.
  - Riders alight, and each gets a retry (ADR-0008) from that floor.
  - Passengers waiting for the car get a retry at `start_s` from their own floor.
  - The car stays idle with its doors closed until `end_s`.
- **At `end_s`:** the car is idle at that floor and eligible again.
- **No eligible car:** if every car serving `src` and `dst` is out of service, the request still gets a response, since the contract requires one. It goes to the car whose outage ends first, which serves it after returning.

## Consequences
- The scenario models a real breakdown and reuses the contract's own re-request mechanism.
- No passenger is lost: the checker verifies that every chain ends in a DROPOFF, unless the drain guard fired.
