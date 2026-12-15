# ADR-0008: Retries: id scheme, timing, honest metric, guards

- Status: Accepted
- Date: 2026-12-15

## Context
The contract says that if the assigned car arrives full, the passenger issues a new request with a new `request_id`. It does not define the new id, when the retry happens, which rows the original request keeps, or how to measure the passenger.

## Decision
- **Id:** `<original_id>-retry<k>`, with k = 1, 2, … for each passenger. Input files with an id matching `-retry\d+$` are rejected.
- **Timing:** the retry request is created at the moment of the bounce (doors open with no room) or the outage (ADR-0010).
  - Its `src` is the floor where the passenger now stands.
  - It goes through normal allocation and gets a new ASSIGN row.
- **Rows:**
  - A bounced request keeps only ASSIGN.
  - An evacuated request (ADR-0010) keeps ASSIGN and PICKUP.
  - The last request of the chain has all three rows.
  - The checker validates chains, not only triples.
- **Metric:** per passenger, from the original ASSIGN to the final DROPOFF. Ride time is the sum of the riding legs; wait time is the total minus the ride.
- **Same passenger:** a retry inherits the passenger's boarding draw (ADR-0009).
- **Guards against livelock:**
  - At most 20 retries per passenger.
  - A drain horizon of 2 h simulated time after the last call (run config).
  - A cap on the number of events at the same timestamp.
  - Breaching a guard ends the run with `drained: false` and a reason in `summary.json`; it never hangs.
  - Boarding requires room, so a car that is full at a floor cannot board a retry at the same open-door instant. That rules out a zero-time loop.

## Consequences
- Overload becomes measurable: retries, bounces and the tail of total time.
- `output.csv` stays valid against the contract schema, and retry chains can be read from the ids alone.
- The scheme is listed as open question 1 for the lecturer.
