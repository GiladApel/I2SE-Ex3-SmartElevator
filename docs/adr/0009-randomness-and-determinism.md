# ADR-0009: Randomness, determinism and tie-breaking

- Status: Accepted
- Date: 2026-12-15

## Context
Boarding time is normally distributed, clipped at `min`, and drawn from `seed` [CONTRACT]. Every allocator must face the same passengers, and outputs must be identical byte for byte across machines [ASSUMPTION NFR]. The contract does not name an RNG algorithm.

## Decision
- **Boarding draws:**
  - `rng = random.Random(seed)`.
  - Draw one `z = rng.gauss(0, 1)` per original request, in `requests.csv` order, before the run starts.
  - On car e: `board_ms = max(min_ms_e, round_half_up((mean_e + std_e·z)·1000))`. The same value is used when that passenger leaves.
  - Retries inherit `z`. The draws do not depend on the allocator.
- **Generator:** `random.Random(f"gen:{seed}:{profile}:{load_factor}:{k}")`, so each experiment cell (profile × load × replicate k, ADR-0016) has its own stream. The uniform generator uses `gen:{seed}:uniform:{k}`. CPython seeds string seeds with SHA-512, which is stable across platforms. A unit test pins the first draws.
- **Information honesty:** snapshots passed to allocators contain no drawn values. Dwell is estimated from the mean.
- **Order at equal timestamps:**
  1. Outage end.
  2. Car events, in the cars' config order.
  3. Outage start.
  4. Calls: original requests in file order, then retries in creation order.
- **Equal costs:** see ADR-0005.
- **Output:** rows appear in processing order, which is chronological. Times are written from integer ms.
- **No hidden nondeterminism:**
  - No wall clock in the core or the simulation. Wall time appears only in `summary.json` → `env`.
  - No iteration over unordered containers in the core; sorts use total-order keys (ADR-0003).
  - No `hash()` of strings.

## Consequences
- The same contract JSON, requests and strategy give the same `output.csv` bytes. Tests run each case twice, and CI compares golden files on both Linux and Windows.
- `gauss` uses libm. In theory a 1-ulp difference across platforms could change a ms rounding. The cross-OS golden test would catch it; the fix would be an integer-only normal approximation.
- Other class simulators will not reproduce our draws. This is open question 3 for the lecturer.
