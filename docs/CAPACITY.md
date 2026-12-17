# Capacity and what-if analysis (Phase 3 — outline)

This document is filled in by `elevsim capacity` and `elevsim report`. Every number and chart between the generated markers comes from result files under `results/capacity/`.

## 1. Question
For each traffic profile, what is the highest arrival rate the building sustains before total passenger time starts to diverge? How does that limit move when the building changes?

## 2. Method
- **Engine.** The same discrete-event simulator, contract configs and allocators as in the main evaluation, with `marginal_cost` and the baselines.
- **Divergence criterion ([ADR-0017](adr/0017-capacity-divergence-criterion.md)).** A rate λ is *sustainable* if, for a majority of R = 5 seeds, the number of people in the system does not grow over the second half of the arrival window. Its least-squares slope, as a share of the arrival rate, must stay at or under 5%.
- **Search.** Bracket from the profile's nominal rate in steps of ×1.5, then bisect until the bracket is within ±2% of its midpoint. `elevsim capacity --spec configs/capacity/office.json` writes every probe to `results/capacity/office/capacity.json`.
- **What-if variants.** Separate, schema-valid contract JSON files in `configs/buildings/whatif_*.json`. The class contract itself never changes.

## 3. Capacity curves (per profile)
<!-- BEGIN GENERATED:capacity-curves -->
_Not generated yet (card C16)._
<!-- END GENERATED:capacity-curves -->

## 4. What-if table

| Variant | Change | Up-peak λ* | Down-peak λ* | Lunch λ* | Inter-floor λ* |
|---|---|---|---|---|---|
<!-- BEGIN GENERATED:whatif-table -->
| _baseline_ | — | — | — | — | — |
<!-- END GENERATED:whatif-table -->

Planned variants: +1 car; an express car that serves every floor; speed +25%; capacity +25%; one car out of service.

## 5. Findings
<!-- BEGIN GENERATED:capacity-findings -->
_Generated in card C16._
<!-- END GENERATED:capacity-findings -->
