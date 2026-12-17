# ADR-0016: Experiment design: paired runs, win counts, ablations

- Status: Accepted
- Date: 2026-12-15

## Context
Averages alone hide variance. The evaluation must show where the gain comes from, and how each method behaves under overload and failures [DECISION].

## Decision
- **Cells:** each cell is one combination of traffic profile × load level × seed index k. There is one request file per cell, and every method runs on the same file.
  - Profiles: up-peak, down-peak, lunch, inter-floor.
  - Loads: 50, 100, 150 and 200% of the profile's nominal rate.
- **Win counts:** a method wins a cell when its mean total time is lower. We report "won X of N", the ties, and a two-sided sign-test p-value computed with `math.comb`.
  - The same count is reported for p95 total time, overall, per profile and per load.
  - A run that ends on a guard (`drained: false`) has metrics over the passengers it delivered only, so they are not comparable. It loses to any drained run, and two undrained runs tie.
  - Averages in the report use only the cells where every method drained.
- **Metrics:** mean, p95 and max of total, wait and ride time; stops; retries; bounces; fallbacks.
- **Ablations:** `selfish` (no delay-to-others term) and `no_capacity_filter`, run on the same cells.
- **Failure scenarios** are added as extra cells: a 10-minute outage of one car (`configs/experiments/outage.json`), and the 200% overload level.
- **Configuration:** `run-config.schema.json#/$defs/Experiment`; `elevsim compare --experiment E` writes `cells.csv` and `comparison.json` (`summary.schema.json#/$defs/Comparison`) to `results/experiments/<name>/`.
- **Runtime:** runs go in parallel processes. Each run stays single-threaded and deterministic.
- **Phase 3:** the same engine drives the capacity search (ADR-0017, to be written).

## Results (2026-12-15, `phase1` and `outage`)
- `phase1` (80 cells, 21 floors, 6 cars): `marginal_cost` won 79 of 80 against `look_eta` and `selfish`, and 80 of 80 against `nearest_car` and `round_robin`, on mean total time. It won 80 of 80 against all four on p95.
  - Its only loss on the mean: inter-floor at 100%, k = 4, by about 1.5 s. It still won p95 there.
  - It is the only non-ablation method that drained every cell.
- Ablation `no_capacity_filter`, first run: the filter lost 10 of 10 cells at 200% load in down-peak and up-peak (p = 0.002), with about twice as many bounces in down-peak.
  - Cause: the filter was unbounded. It sent a caller to a far car at any price to avoid one predicted bounce, at a median of +80 s in cost and +117 s in pickup.
  - Fixed by bounding it to one wasted stop (ALGORITHM §5). The numbers in this section are from the fixed core.
- Ablation `no_capacity_filter`, fixed core: 65 of 80 cells are identical, the mean is a draw (won 9, lost 6, p = 0.61), and the filter helps the tail (p95 won 11, lost 4). At 200% load it won 9 of 10 non-tied p95 cells (p = 0.021).
- `outage`: `marginal_cost` won 10 of 10 against every baseline; the capacity-filter ablation is a draw.
- Rerun on 2026-12-16 with the current core (`79fdc6dc`, after C9): every cell is identical; only the core hash and the wall time changed. The README tables are generated from these files by `elevsim report`.
- **C13 evaluation (2026-12-17, `eval` and `eval_outage`).** The same grid with ten seeds (160 cells, 960 runs) plus 80 outage cells (all four profiles, 100% and 150% load). The README main story and conclusion are generated from these files.
  - `marginal_cost` had the lowest mean of all four methods in 158 of 160 cells; both losses are inter-floor at 100%. With a car out of service: 79 of 80.
  - Against `look_eta` it also waits and rides less and makes fewer stops per passenger, so no cost appears against the baselines.
  - The trade-offs sit inside the method. The capacity filter wins the tail at 200% load (p95 15 won, 5 lost) but lengthens the single worst trip in the paired cells. Each decision costs a median of about half a millisecond on the native host for the overload run.
- NFR-03: 1,000 runs × 502 requests in 38.8 s with 16 worker processes (`pytest -m slow tests/perf`).

## Consequences
- Claims in the README take the form "won 74 of 80", generated from the result files.
- Trade-offs, such as a better mean bought with a worse tail, stay visible.
