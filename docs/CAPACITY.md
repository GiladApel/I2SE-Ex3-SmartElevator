# Capacity and what-if analysis (Phase 3)

`elevsim capacity` and `elevsim whatif` write the result files under `results/capacity/`; `elevsim report` writes every number and chart between the generated markers from them.

## 1. Question
For each traffic profile, what is the highest arrival rate the building sustains before total passenger time starts to diverge? How does that limit move when the building changes?

## 2. Method
- **Engine.** The same discrete-event simulator, contract configs and allocators as in the main evaluation, with `marginal_cost` and the baselines.
- **Divergence criterion ([ADR-0017](adr/0017-capacity-divergence-criterion.md)).** A rate λ is *sustainable* if, for a majority of R = 5 seeds, the number of people in the system does not grow over the second half of the arrival window. Its least-squares slope, as a share of the arrival rate, must stay at or under 5%.
- **Search.** Bracket from the profile's nominal rate in steps of ×1.5, then bisect until the bracket is within ±2% of its midpoint. `elevsim capacity --spec configs/capacity/office.json` writes every probe to `results/capacity/office/capacity.json`.
- **What-if variants.** Separate, schema-valid contract JSON files in `configs/buildings/whatif_*.json`, each one change to the 21-floor, 6-car office. The class contract itself never changes. `elevsim whatif --spec configs/capacity/whatif_office.json` repeats the search for `marginal_cost` on each variant, with the same profiles, seeds and criterion (`results/capacity/office/whatif.json`).
  - `plus_car`: a seventh car like the others.
  - `express`: a seventh car that stops only at the lobby and floors 11–20, at the same speed. Against `plus_car`, it shows what serving fewer floors buys.
  - `speed`: maximum speed +25% (0.7 → 0.875 floors/s), acceleration unchanged.
  - `capacity`: +25% per car (13 → 16 persons, 1,000 → 1,250 kg).
  - `minus_car`: one car out of service for the whole window (five cars).
  - The building's occupants stay at 1,000, so a profile's arrival rate at a given load is the same in every variant.

## 3. Capacity curves (per profile)
<!-- BEGIN GENERATED:capacity-curves -->
![Mean total time against arrival rate, per traffic profile and method](img/capacity-curves.svg)

Each point is a load the search ran, averaged over 5 seeds; a line stops at the last sustainable load. λ* is the midpoint of the final bracket, within ±2%, in calls per minute.

| Profile | Smart (ours) | First arrival (LOOK) | Nearest car | Round robin | Ours vs the best baseline |
|---|---|---|---|---|---|
| Up-peak | **38.8** | 28.9 | 21.8 | 31.9 | +22% (Round robin) |
| Down-peak | **43.8** | 30.6 | 16.3 | 29.2 | +43% (First arrival (LOOK)) |
| Lunch | **53.8** | 33.3 | 31.6 | 37.5 | +43% (Round robin) |
| Inter-floor | **57.6** | 43.7 | 36.7 | 43.7 | +32% (First arrival (LOOK)) |

_Core `79fdc6dc2c55`, building `configs/buildings/office_21f_6c.json`. Regenerate: `elevsim capacity --spec configs/capacity/office.json`, then `elevsim report`._
<!-- END GENERATED:capacity-curves -->

## 4. What-if table

<!-- BEGIN GENERATED:whatif-table -->
| Variant | Change | Up-peak λ* | Down-peak λ* | Lunch λ* | Inter-floor λ* |
|---|---|---|---|---|---|
| _baseline_ | 6 cars, as in §3 | 38.8 | 43.8 | 53.8 | 57.6 |
| `plus_car` | +1 car (7) | 46.7 (+20%) | 50.3 (+15%) | 65.5 (+22%) | 69.3 (+20%) |
| `express` | +1 express car (lobby and floors 11–20) | 50.1 (+29%) | 51.8 (+18%) | 65.5 (+22%) | 69.3 (+20%) |
| `speed` | Speed +25% (0.7 → 0.875 floors/s) | 39.9 (+3%) | 44.9 (+2%) | 53.8 (+0%) | 57.6 (+0%) |
| `capacity` | Capacity +25% (13 → 16 persons, 1,250 kg) | 45.6 (+17%) | 48.0 (+9%) | 61.7 (+15%) | 67.4 (+17%) |
| `minus_car` | One car out of service (5) | 31.9 (-18%) | 34.5 (-21%) | 43.7 (-19%) | 44.9 (-22%) |

λ* of `marginal_cost` in calls per minute, with the change from the baseline. Each limit is within ±2%, so a change under ±4% is within the two searches' resolution.

_Core `79fdc6dc2c55`. Regenerate: `elevsim whatif --spec configs/capacity/whatif_office.json`, then `elevsim report`._
<!-- END GENERATED:whatif-table -->

## 5. Findings
<!-- BEGIN GENERATED:capacity-findings -->
- **The method.** `marginal_cost` sustains 22–43% more traffic than the best baseline, ahead in 4 of 4 profiles (§3).
- **The largest gain** is +1 express car (lobby and floors 11–20): +18% to +29%. The smallest is speed +25% (0.7 → 0.875 floors/s): +0% to +3% (within the resolution).
- **Method or car.** On average over the profiles, `marginal_cost` gains more over the best baseline (+35%) than a seventh car gains for `marginal_cost` (+19%).
- **Express or ordinary.** An express car adds more than an ordinary one in up-peak; about the same in down-peak, lunch and inter-floor.
- **Speed or size.** Speed +25% adds less than capacity +25% in up-peak, down-peak, lunch and inter-floor.
- **One car out of service** lowers the limit by 18–22%. With five cars, `marginal_cost` sustains more than the best baseline with six in down-peak and lunch; about the same in up-peak and inter-floor.
- Differences under ±4% are within the search's resolution and are called "about the same".
<!-- END GENERATED:capacity-findings -->
