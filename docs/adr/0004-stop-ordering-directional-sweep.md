# ADR-0004: Stop ordering by a directional sweep owned by the core; brake-point retargeting

- Status: Accepted
- Date: 2026-12-15

## Context
The contract only allocates a car. It says nothing about who orders that car's stops or how, yet the order decides every passenger's time. Allocation is final, so the stop order must keep the promises made at allocation time.

## Options
1. **Directional sweep for every car** (collective control adapted to destination dispatch): one deterministic function in the core. Strategies only choose the car.
2. **Free best insertion** (dial-a-ride style): the allocator picks where the pickup and drop-off go in the route. O(N²)–O(N³) per car, risk of starvation, and zig-zag routes where a passenger rides away from their destination.
3. **Each strategy orders its own stops.**

## Decision
Option 1. `elevcore.route.plan(car, now)` builds the stop list, with d = the car's current direction:
- **Phase A:** tasks ahead in direction d, nearest first: drop-offs of onboard passengers, pickups of waiting passengers going d, and those passengers' drop-offs.
- **Turnaround:** if a waiting passenger going −d has `src` ahead, beyond the last Phase A stop, the car continues to the farthest such `src`.
- **Phase B:** a sweep in −d covering pickups and drop-offs of passengers going −d.
- **Phase C:** pickups going d whose `src` was behind the car (or is no longer stoppable), and their drop-offs, on the next sweep in d.
- Stops on the same floor, within a phase or across adjacent phases, merge into one.

Rules at and between stops:
- **Departure direction at a stop.** After alighting, keep d if any task still needs d: onboard passengers, pickups beyond this floor in d (either direction), or waiting passengers here going d. Otherwise reverse if any task remains, else go idle.
- **Who boards.** Passengers waiting at the stop board only if their direction equals the departure direction. An idle car takes the direction of its first assigned passenger.
- **Retargeting a moving car.** Two trips from rest have identical speed profiles until the shorter one starts braking (verified in the planning spike to 4e-11 floors).
  - A car that left floor `a` at `t0` toward target `T` may switch to stop floor `f` in the same direction while `now ≤ t0 + brake_ms[min(|T−a|, |f−a|)]`. It then arrives at `t0 + travel_ms[|f−a|]`.
  - After that point, a floor nearer than `T` waits for the next sweep, and `T` stays the first stop.

The simulator runs the same `plan()` to decide where a car goes next, so the predicted order is the actual order.

## Consequences
- No passenger ever rides away from their destination, and waits are bounded by sweeps.
- Evaluating a plan is O(N log N) per car.
- Strategy comparisons isolate the effect of car choice.
- We give up the extra gains of free insertion. It is recorded as a possible Phase 3 variant.
