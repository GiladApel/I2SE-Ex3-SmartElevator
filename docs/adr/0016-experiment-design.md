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
- **Metrics:** mean, p95 and max of total, wait and ride time; stops; retries; bounces; fallbacks.
- **Ablations:** `selfish` (no delay-to-others term) and `no_capacity_filter`, run on the same cells.
- **Failure scenarios** are added as extra cells: a 10-minute outage of one car, and the 200% overload level.
- **Runtime:** runs go in parallel processes. Each run stays single-threaded and deterministic.
- **Phase 3:** the same engine drives the capacity search (ADR-0017, to be written).

## Consequences
- Claims in the README take the form "won 74 of 80", generated from the result files.
- Trade-offs, such as a better mean bought with a worse tail, stay visible.
