# ADR-0017: Capacity: the divergence criterion and the search

- Status: Accepted
- Date: 2026-12-17

## Context
Phase 3 asks for the highest arrival rate a building sustains, per traffic profile and method, and for how that limit moves when the building changes (CAPACITY.md, US-11). A finite run always ends, so "sustainable" needs a test that a run can answer. That test must be robust to seed noise near saturation, and cheap enough to repeat inside a search.

## Options
- **Mean total time against a ceiling** (for example 120 s). Simple, but the ceiling is arbitrary and differs per profile. It also mixes slow-but-stable service with a growing backlog.
- **Did the run drain?** Every run drains eventually once arrivals stop, so this only measures the drain horizon.
- **The trend of the number of people in the system.** In a stable queue it fluctuates around a level. Past capacity it grows at about (arrival rate − service rate). It needs no ceiling, and dividing the slope by the arrival rate makes it comparable across profiles and buildings. Chosen.

## Decision
- **Signal.** N(t) is the number of people in the system: called, and not yet delivered at the end of their retry chain (ADR-0008). It is sampled every 10 s.
- **Window.** The second half of the arrival window (the profile's `duration_s`, 3,600 s by default). The first half is warm-up.
- **Test.** The least-squares slope of N(t) over the window, divided by the arrival rate, is the *growth*: the share of arrivals that pile up. A run is stable when growth ≤ θ = 0.05. A run that a guard ends inside the window (retry limit, event cap) diverged.
- **Majority.** A load is sustainable when most of R = 5 seeds are stable. The seeds are the generator's replicate streams (ADR-0009).
- **Search.** Loads are multiples of the profile's nominal rate.
  - Bracket from 1.0 in steps of ×1.5, up or down, within [1/32, 32]. The step bounds the overshoot, because runs far past capacity are slow.
  - Then bisect until the bracket's half-width is at most 2% of its midpoint.
  - λ* is the midpoint, reported in calls per minute and in % of the building's occupants per 5 minutes (the CIBSE handling-capacity unit).
- **Run length.** Each run stops just after the arrival window (the drain horizon is set to the window's end), since nothing after it is measured.
- **Configuration:** `run-config.schema.json#/$defs/Capacity` (`configs/capacity/`). `elevsim capacity --spec S` writes `results/capacity/<name>/capacity.json`, with every probe: load, rate, growth per seed, end reason, mean total time.

## Results (2026-12-17, `configs/capacity/office.json`)
The benchmark office (21 floors, 6 cars, 1,000 occupants), four profiles, four methods, five seeds: 16 searches, 9.4 minutes with 16 processes. Every search was monotone: no sustainable probe lies above an unsustainable one.

| Profile | `marginal_cost` λ* (calls/min) | % of occupants / 5 min | Best baseline | Gain |
|---|---|---|---|---|
| Up-peak | 38.8 | 19.4 | `round_robin` 31.9 | +22% |
| Down-peak | 43.8 | 21.9 | `look_eta` 30.6 | +43% |
| Lunch | 53.8 | 26.9 | `round_robin` 37.5 | +43% |
| Inter-floor | 57.6 | 28.8 | `look_eta` and `round_robin` 43.7 | +32% |

- `nearest_car` cannot sustain the nominal up-peak and down-peak rates (λ* at 0.91× and 0.74×).
- The curves and the what-if variants (card C16) are generated into [CAPACITY.md](../CAPACITY.md); these numbers are read from `results/capacity/office/capacity.json`.

## Consequences
- With θ = 5%, λ* lies slightly above the true service rate: a load that piles up 5% of its arrivals still passes. Growth equals 1 − μ/λ for a queue with service rate μ, so λ* ≤ μ / 0.95, about 5% above μ. The bias is the same for every method and building, so comparisons hold. The probes are kept so the curves can show it.
- Near saturation, growth is noisy across seeds (a few % either way at 3,600 s). The majority of five absorbs most of it; ±2% is the precision of the search, not the accuracy of the limit.
- The search assumes that sustainability falls with load. The recorded probes show where that fails.
- The same engine, allocators and contract configs as the evaluation (ADR-0016), so a capacity result is reproducible from its spec and the core hash.
