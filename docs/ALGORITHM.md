# Allocation method (spec item 5)

The formal problem is in [`SRS.md` §2](SRS.md#2-the-optimization-problem). Each decision has an ADR: [0004](adr/0004-stop-ordering-directional-sweep.md) for stop ordering and [0005](adr/0005-allocation-marginal-cost.md) for allocation.

## 1. Idea in one paragraph
Every car orders its stops with the same directional sweep, so a car's future is predictable from its current state. When a new passenger calls, we ask each car how much later everybody would arrive if it took this passenger. The answer counts the new passenger's own trip plus the delay added to the passengers the car already carries or has promised to collect. We pick the car with the smallest increase. A car that would overflow its capacity on the way is skipped.

## 2. Methods compared

| Method | Chooses the car by | Per request | Notes |
|---|---|---|---|
| `round_robin` (FCFS) | next eligible car after the previous choice | O(M) | stateful, PC-only baseline |
| `nearest_car` | smallest \|last passed floor − src\| | O(M) | ignores direction and load |
| `look_eta` | earliest predicted pickup under the sweep | O(M·N log N) | classic collective control |
| **`marginal_cost`** | smallest increase in total predicted passenger time; capacity filter | O(M·(N log N + P)) | **proposed** |
| `selfish` (ablation) | smallest predicted time of the new passenger only | O(M·(N log N + P)) | removes the key idea |
| `no_capacity_filter` (ablation) | as `marginal_cost`, without the filter | same | shows the value of the filter |
| Free insertion (rejected) | best pickup/drop-off positions in the route | O(M·N²)–O(M·N³) | zig-zags, starvation, too slow on the ESP32 |
| Batching / lookahead (excluded) | joint assignment of calls in a time window | exponential or ILP | violates ASSIGN-at-call-time |
| Exact reoptimization (rejected) | set partitioning, as in Friese & Rambau 2006 and Hiller et al. 2014 | ILP | not online-cheap; not explainable in 5 minutes |
| RL dispatching (rejected) | learned policy, as in Crites & Barto 1998 | training | not explainable, needs a trained model on the board |

M is the number of cars, N the planned stops per car, P the passengers assigned to a car.

## 3. Route model (shared by all methods)
`route.plan(car, snap, now, extra=None)` returns ordered stops with predicted times. Time is integer ms. Tables come from the PC: `travel_ms[d]` and `brake_ms[d]`.

```text
plan(car, snap, now, extra):                       # core/src/route.cpp == tests/reference/route.py
    pax = onboard (drop-offs) + waiting (pickups) + extra
    d   = snap.dir, or toward the first rider's dst / first waiter's src (its own dir if on this floor)

    next_stop(pos, d, inclusive):                   # candidates strictly ahead (or incl. pos)
        far  = farthest floor ahead among onboard dsts and waiting srcs (any direction)
        S    = onboard dsts ahead + srcs ahead of waiters going d
             + far, if a waiter going -d stands at far      # the turnaround
        return nearest floor of S in direction d

    serve(stop s, arriving in d):
        alight riders with dst = s                  # DROPOFF time = doors open
        dep = d    if anything lies ahead in d (rider dst, waiter src, or a waiter here going d)
            = -d   if anything is left at all, else 0 (idle)
        board waiters at s going dep                # PICKUP time = doors open
        depart = open + (alight + board) * board_mean_ms + door_close_ms

    start by snapshot mode:
        IDLE / CLOSING / OUT : ready = max(now, t_ms); the current floor may be the next stop (reopen)
        OPEN                 : current floor is stop 0; matching waiters board at max(now, aux_ms);
                               depart = max(now, t_ms) + boarders * board_mean_ms + door_close_ms
        MOVING (left a at t0 for target T):
            if now > t0 + brake_ms[|T-a|]  : first stop = T            (committed, possibly empty)
            else first stop = first candidate c of S with now <= t0 + brake_ms[min(|T-a|, |c-a|)],
                 or the nearest floor it can still brake for;  arrive = t0 + travel_ms[|c-a|]
    loop: s = next_stop(pos, d); if none, reverse d; if still none, reopen at pos
          arrive = previous depart + travel_ms[|s - pos|]; serve(s)
    return stops, pickup_ms[], drop_ms[], pickup_stop[], drop_stop[], load after each stop
```

**Moving-car retarget.** Two trips from rest have identical speed profiles until the shorter one starts braking, so the arrival time of a new nearer or farther stop is still a table lookup. The planning spike checked this numerically to within 4·10⁻¹¹ floors.

## 4. Proposed method: `marginal_cost`

```text
allocate_marginal(cars, snaps, src, dst, now, count_others=True, cap_filter=True):
    best = None
    for i, car in enumerate(cars):                       # config order
        if not (car.serves(src) and car.serves(dst)):  record(i, "does_not_serve"); continue
        if snaps[i].mode == OUT_OF_SERVICE:            record(i, "out_of_service"); continue
        base = cached plan(car, snaps[i], now)             # without the new passenger
        new  = plan(car, snaps[i], now, extra=[src, dst])
        own  = new.drop_ms[new_passenger] - now
        delay = sum(new.drop_ms[p] - base.drop_ms[p] for p in existing) if count_others else 0
        if cap_filter and new.max_load(pickup..drop-off) > car.capacity:
            record(i, "capacity", own, delay); continue
        cost = own + delay
        key  = (cost, new.pickup_ms[new_passenger], i)
        best = min(best, (key, i))
    over = cheapest car filtered only by capacity     # key (cost, pickup, i)
    if over is not None and (best is None or cost[best] > cost[over] + stop_ms(over)):
        best = over; capacity_relaxed = True             # stop_ms = door_open + door_close + board_mean
    if best is None:                                     # all eligible cars out of service (ADR-0010)
        best = eligible car whose outage ends first
    return Decision(best, costs, candidates)
```

**Implementation.** Written once, in C++ (`core/src/strategies.cpp`, `route.cpp`). `tests/reference/` is a literal Python transcription of this pseudocode, used only as a test oracle (ADR-0003).

**Properties.**
- `delay ≥ 0` always. Adding a passenger only adds stops and dwell under a sweep; it never reorders existing stops. This is a property test.
- No floats and no division, so the board computes the same integers as the PC.
- With `count_others=False` the same function is the `selfish` ablation.

**Complexity.**
- One plan per car with the extra passenger: O(N log N) to sort the stops, plus O(N + P) to walk them. The plan without the new passenger is cached until the car's state changes.
- Per request: O(M·(N log N + P)).

## 5. Capacity, restricted floors, ties
- **Capacity**: `min(max_persons, ⌊max_weight_kg / passenger_kg⌋)`, with `passenger_kg` = 75 (ADR-0007).
  - The filter checks the predicted load on every segment between the new pickup and the new drop-off.
  - The filter is **bounded**. A predicted overflow costs about one wasted stop (`door_open + door_close + board_mean` of that car). So the cheapest overflowing car is still chosen, as a relaxed decision, when every non-overflowing car costs more than that extra. The same happens when no car passes the filter.
  - Why the bound: the unbounded filter sent callers to far cars at any price, with a median of +80 s in the 200% down-peak cell, to avoid a single bounce. It then lost that cell to `no_capacity_filter` by 265 s to 159 s on the mean (ADR-0016 → Results). The regression test is `tests/integration/test_failures.py::test_capacity_filter_does_not_collapse_at_double_down_peak`.
  - Because the simulator executes the same plan, a `marginal_cost` car arrives full only after a relaxed decision.
  - Baselines do not filter, so they can hit full cars, and passengers retry (ADR-0008).
- **Restricted floors**: a car is a candidate only if it serves both `src` and `dst` (contract rules 6 and 8). Distance is the difference of floor numbers, also across floors the car skips.
- **Ties**: lower cost, then earlier predicted pickup, then config order. The same rule applies on the PC and the board.

## 6. Hand-solved scenario (golden test `tests/golden/hand_4x2`)

**Building** (`configs/buildings/hand_4x2.json`, schema-valid):
- floors 0–3;
- car **A** at floor 0, car **B** at floor 3, both serving 0–3;
- `max_persons` 4, `max_weight_kg` 400 → capacity 4;
- v = 1 floor/s, a = 1 floor/s²;
- doors 1 s open and 1 s close;
- boarding mean 1 s, std 0, min 1 s, so every number is a whole second.

Tables: `travel = [0, 2, 3, 4] s`, `brake = [0, 1, 2, 3] s`. For d ≥ v²/a = 1 the profile is a trapezoid: d/v + v/a.

**Requests**: R1 at t = 0, from 0 to 3. R2 at t = 3, from 1 to 2.

**R1 (t = 0, 0→3)**

| Car | Plan | PICKUP | DROPOFF | own | delay | cost |
|---|---|---|---|---|---|---|
| A (idle at 0) | open at 0 → 1; board → 2; close → 3; travel 3 floors → 7; open → 8 | 1 | 8 | 8 | 0 | **8** |
| B (idle at 3) | travel 3 floors → 4; open → 5; board → 6; close → 7; travel → 11; open → 12 | 5 | 12 | 12 | 0 | 12 |

Every method picks **A**.

**R2 (t = 3, 1→2).** At t = 3, A's doors have just closed. Car events come before calls at equal times, so A has already departed from floor 0 toward floor 3. B is idle at floor 3.

Can A still stop at floor 1? It departed at t = 3, so the deadline is 3 + `brake[min(3, 1)]` = 3 + 1 = 4 ≥ now = 3. Yes, it can retarget.

| Car | Plan with R2 | PICKUP R2 | DROPOFF R2 | own R2 | R1 drop-off (was 8) | delay | cost |
|---|---|---|---|---|---|---|---|
| A | arrive 1 at 3+2 = 5; open 6; board → 7; close → 8; travel → 10; open 11 (R2 off); alight → 12; close → 13; travel → 15; open 16 | 6 | 11 | 8 | 16 | 8 | 16 |
| B | depart 3 → floor 1 (turnaround for an up passenger) at 6; open 7; board → 8; close → 9; travel → 11; open 12 | 7 | 12 | 9 | — | 0 | **9** |

| Method | Picks for R2 | Why | Total time R1 + R2 |
|---|---|---|---|
| `marginal_cost` | **B** | 9 < 16: taking R2 in A would cost R1 eight seconds | **8 + 9 = 17 s** |
| `selfish` | A | 8 < 9 (own time only) | 16 + 8 = 24 s |
| `nearest_car` | A | \|0 − 1\| = 1 < \|3 − 1\| = 2 | 24 s |
| `look_eta` | A | pickup 6 < 7 | 24 s |
| `round_robin` | B | next after A | 17 s (by luck) |

The scenario shows the key idea in one request. `marginal_cost` gives up one second for R2 to save eight for R1. The ablation (`selfish`) and two baselines miss it.

**Expected `output.csv` for `marginal_cost`** (the golden file):

```csv
request_id,time_s,src,dst,elevator_id,event,floor
R1,0.000,0,3,A,ASSIGN,0
R1,1.000,0,3,A,PICKUP,0
R2,3.000,1,2,B,ASSIGN,1
R2,7.000,1,2,B,PICKUP,1
R1,8.000,0,3,A,DROPOFF,3
R2,12.000,1,2,B,DROPOFF,2
```

**Executable proof.** `tests/golden/hand_4x2/expected_<strategy>.csv` holds the byte-exact `output.csv` of this scenario for every strategy, produced by the full engine and the C++ core. The doctest `core/tests/test_strategies.cpp` checks the candidate table above number by number, plus a capacity variant: with capacity 1, car A is filtered out for R2.

## 7. References
Checked on 2026-12-17 (card C13): journal articles against Crossref, books and standards against publisher and library listings.
- Barney, G., Al-Sharif, L. *Elevator Traffic Handbook: Theory and Practice*, 2nd ed., Routledge, 2016. Traffic profiles, up-peak sizing.
- Siikonen, M.-L. *Planning and Control Models for Elevators in High-Rise Buildings*, doctoral thesis, Helsinki University of Technology, Systems Analysis Laboratory Research Report A68, 1997. Traffic patterns, call allocation.
- Koehler, J., Ottiger, D. "An AI-based approach to destination control in elevators", *AI Magazine* 23(3), 2002, p. 59 ff. doi:10.1609/aimag.v23i3.1657. Destination control in practice.
- Ruokokoski, M., Sorsa, J., Siikonen, M.-L., Ehtamo, H. "Assignment formulation for the Elevator Dispatching Problem with destination control and its performance analysis", *European Journal of Operational Research* 252(2), 2016, pp. 397–406. doi:10.1016/j.ejor.2016.01.019.
- Friese, P., Rambau, J. "Online-optimization of multi-elevator transport systems with reoptimization algorithms based on set-partitioning models", *Discrete Applied Mathematics* 154(13), 2006, pp. 1908–1931. doi:10.1016/j.dam.2006.03.034.
- Hiller, B., Klug, T., Tuchscherer, A. "An exact reoptimization algorithm for the scheduling of elevator groups", *Flexible Services and Manufacturing Journal* 26(4), 2014, pp. 585–608. doi:10.1007/s10696-013-9175-6.
- Jaw, J.-J., Odoni, A., Psaraftis, H., Wilson, N. "A heuristic algorithm for the multi-vehicle advance request dial-a-ride problem with time windows", *Transportation Research Part B* 20(3), 1986, pp. 243–257. doi:10.1016/0191-2615(86)90020-2. Insertion heuristics.
- Crites, R., Barto, A. "Elevator group control using multiple reinforcement learning agents", *Machine Learning* 33(2–3), 1998, pp. 235–262. doi:10.1023/A:1007518724497.
- CIBSE *Guide D: Transportation systems in buildings*, 2020. Handling-capacity targets. A 2025 edition has since superseded it; the targets used here are from 2020.
- EN 81-20:2020. Rated load per person (75 kg), the basis of its rated-load table.
