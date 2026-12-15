# ADR-0005: Marginal-cost allocation, baselines, ablations, tie-breaking

- Status: Accepted
- Date: 2026-12-15

## Context
The objective is total passenger time, ASSIGN to DROPOFF [CONTRACT]. The decision is made online and is final. It has to run on a microcontroller and be explainable in a short presentation.

## Options
1. **Nearest car / earliest pickup (ETA).** O(M) or O(M·N). Ignores the passengers already in the car.
2. **Marginal cost under the fixed sweep.** Pick the car whose plan's total predicted passenger time grows least. O(M·N log N).
3. **Free insertion with reoptimization**, or exact set partitioning (Friese & Rambau 2006; Hiller et al. 2014). Better in theory, too heavy for an ESP32, harder to explain.
4. **Batching / lookahead**, which holds calls for a window and assigns them jointly. Excluded by the contract: ASSIGN happens at call time and the allocation is final.

## Decision
Option 2, implemented as `marginal_cost`:
- The cost of car e is `cost(e) = (drop_new − now) + Σ_{p ∈ P_e} (drop_with(p) − drop_without(p))`.
- All terms are predicted by `route.plan` with the mean boarding time, in integer ms.

**Hard filters:**
1. The car serves both `src` and `dst` (contract rule 8).
2. The car is in service (ADR-0010).
3. The predicted onboard count never exceeds the effective capacity (ADR-0007) at any stop between the new passenger's pickup and drop-off.

Filter 3 is relaxed, and the decision trace records `capacity_relaxed: true`, in two cases:
- it removes every car;
- the cheapest car it removes costs less than the cheapest remaining car minus one stop of the removed car (`door_open + door_close + board_mean`).

The cheapest removed car is then chosen (amended 2026-12-15, see ALGORITHM §5). Filters 1 and 2 are relaxed only as ADR-0010 says.

**Ties:** lowest `cost`, then earliest predicted pickup, then the car's position in the contract config.

**Baselines** share the same interface and are executed by the same sweep:
- `round_robin` (FCFS): the next eligible car (serving both floors, in service) after the previous choice; if every serving car is out, the one back first (ADR-0010). Runs on the PC only, because it keeps state.
- `nearest_car`: the smallest `|last_passed_floor − src|`.
- `look_eta`: the earliest predicted pickup under the sweep. This is classic collective control.

**Ablations:**
- `selfish`: counts only the new passenger, without the delay added to others. This tests the key idea.
- `no_capacity_filter`.

## Consequences
- Each decision is explainable as a table of candidates. That table is the decision trace (ADR-0013, DESIGN).
- The cost uses only data a real controller has: positions, plans and means. It never uses a drawn random value.
- Complexity per request is O(M·(N log N + P)). Each car's plan without the new passenger is cached until that car's state changes.
