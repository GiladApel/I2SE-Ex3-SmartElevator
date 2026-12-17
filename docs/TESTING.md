# Testing strategy (spec item 9)

Rule: **every change comes with tests, written first (TDD).** No module is merged without its tests, and CI must be green on Linux and Windows (ADR-0015).

## 1. Levels

| Level | Where | What | Runs |
|---|---|---|---|
| Unit | `tests/unit/` | One module at a time: contract I/O and §13 rules, ms parse/format, motion tables, route phases, strategies, protocol handler, checker rules, metrics | every push |
| Property | `tests/property/` | Hypothesis-generated buildings, cars and requests; invariants in §2 | every push |
| Golden | `tests/golden/` | Byte-exact `output.csv` for the contract example (std = 0), the hand-solved scenario ([ALGORITHM §6](ALGORITHM.md#6-hand-solved-scenario-golden-test-testsgoldenhand_4x2)) and one scenario per baseline | every push, both OS |
| Integration | `tests/integration/` | Simulator + `RemoteAllocator` through `LoopbackTransport` and the mock board (TCP on localhost); fault injection: timeouts, disconnects, invalid answers; paired experiments (same file per cell, results independent of the process pool) | every push |
| End-to-end | `tests/e2e/` | CLI: `generate → simulate → check → metrics`; exit codes; the checker runs inside `simulate` | every push |
| C++ unit | `core/tests/` (doctest, CTest) | Codec, route phases, strategies, protocol errors; ASan/UBSan on Linux | every push |
| Differential + parity | `tests/parity/`, `tests/reference/` | Golden vectors from the Python reference must match the C++ core via ctypes and via `elevcore_host`; hypothesis feeds random snapshots to both | every push (`core.yml`) |
| Architecture | `tests/arch/` | Dependency direction (Python reaches the core only via `corelib`); C++ core source lint (no `float`/`double`/`long`, no unordered iteration); contract frozen (schema == contract block, pinned sha256) | every push |
| Performance | `tests/perf/` | NFR-02 (10,000 requests, 30 floors, 8 cars) every push; NFR-03 (1,000 paired runs × 500 requests in a process pool) opt-in with `-m slow` | every push / manual |
| Hardware | `tests/hardware/` (`-m hardware`) | Parity on the real board over USB and WiFi; round-trip timing | manual, when the board is present |
| Mutation | `mutmut` on `src/elevcore` | Score published in §6 | manual + weekly CI (Linux) |
| GUI | `gui/tests/*.test.js` (`node --test`) | CSV parsing, position interpolation | every push |
| Explain | `tests/unit/test_explain.py`, `gui/tests/lib.test.js` | `elevsim explain` and the viewer's journey and cost table agree on the same shipped runs (a bounce with a retry, a plain trip) | every push |
| Report | `tests/unit/test_report.py` | `elevsim report` replaces only the text between markers; the deliverables map links existing files only; the output is deterministic; the committed README sections, `gui/evidence.json` and the chart equal a fresh render; the experiment results carry the current core hash; the viewer runs rebuild byte for byte; the C13 tables (wins against every baseline per cell, tail and cost averaged over paired cells only, identical-cell count) on hand-made cells | every push |

## 2. Invariants, checked on every output
`elevsim.check.check_run` implements these. It runs **at the end of every CLI run**, not only in tests, and the CLI exits non-zero with the first violation.

1. The header is exactly `request_id,time_s,src,dst,elevator_id,event,floor`, and every row is valid against `OutputCsvRow`.
2. Every input request has exactly one ASSIGN, with `time_s` equal to the request time (to 1 ms) and `floor` equal to `src`.
3. Each completed request has exactly three rows, in the order ASSIGN ≤ PICKUP ≤ DROPOFF, all with the same `elevator_id` and with floors `src`, `src`, `dst`.
4. Retry chains are well formed. `<id>-retry<k>` exists only if `<id>` (or `-retry<k−1>`) has no DROPOFF. The chain ends in a DROPOFF, unless the run reports `drained: false`.
5. The assigned car serves both `src` and `dst` (contract rule 8).
6. Capacity is never exceeded. Per-car occupancy is rebuilt from the PICKUP and DROPOFF rows; at equal times DROPOFF is applied before PICKUP.
7. Cars stop only on floors they serve.
8. Travel is physically possible:
   - Between consecutive visible stops of a car **on different floors**: Δt ≥ `door_close + travel_ms[|Δfloor|] + door_open`.
   - The first stop: Δt ≥ `travel_ms[|floor − initial_floor|] + door_open` from t = 0.
   - Rows at the same floor are not checked against each other. A late boarder's PICKUP during an open-door dwell (ADR-0006) sits at a different `time_s` but belongs to the same physical stop.
   - Metrics count stops from the trace's doors-opened events, not from rows.
9. `time_s` never decreases along the file.
10. Determinism: running the same input twice gives the same bytes. Tests and CI check this; the CLI does not, because it would double the run time.

The checker uses only the contract files plus the retry id scheme, so it can also check outputs produced by other simulators.

## 3. Verification of each spec item

| # | Spec item | Verified by |
|---|---|---|
| 1 | Repository | CI badge; tagged releases; README map generated (`elevsim report`) |
| 2 | Optimization problem | Review of `SRS.md` §2; the cost function matches it (unit tests on cost terms) |
| 3 | High-level design | Architecture test enforces the component boundaries in `DESIGN.md` §1 |
| 4 | Low-level design | `mypy --strict` on the public APIs listed in `DESIGN.md` §5 |
| 5 | Allocation method | Hand-solved golden; strategy unit tests; parity; ablation results |
| 6 | Simulation JSON (contract) | Schema + §13 negative tests (one per rule); contract-frozen test |
| 7 | Request list + generator | CSV round trip; sort rule; generator determinism; servability (rule 6); profile shares within tolerance |
| 8 | Simulation + GUI | Golden files; property tests; e2e; GUI node tests + manual replay check |
| 9 | Testing strategy | This document; coverage ≥ 85%; mutation score |
| 10 | Output format | Checker invariants 1–9 on every run |
| 11 | ESP32 + WiFi | Same C++ source on PC and board; parity: reference, local, host, mock (CI), Wokwi, real board over USB and WiFi; fallback tests; firmware builds in CI |
| 12 | Conclusion | Results generated by `elevsim report` from result files; no numbers typed by hand |

## 4. Equivalence (parity) test
- **Inputs.** A fixed request file per benchmark scenario: small, medium, and an overload slice.
- **Command.** `elevsim parity --config C --requests F --targets local,loopback,host,mock[,serial:COMx][,tcp:HOST]`.
- **Reference.** `src/` may not import `tests/reference/`. Instead, `tests/integration/test_remote_parity.py` adds the reference as one more target, in the same comparison as local, loopback, host and mock.
- **Method.** Every request in the file is sent through each target with the **same snapshot**, taken from the local run.
- **Report** (Markdown + JSON in `results/parity/`):
  - number of requests compared;
  - mismatches in the chosen car and in `costs_ms`, with the first five shown in full;
  - fallbacks;
  - round-trip median and max, and the board's `compute_us` median and max.
- **Pass condition.** 0 mismatches.
- **Coverage by environment.** CI covers reference, local (ctypes), host and mock, plus a firmware build. Wokwi and the real board are run manually and their reports committed.

## 5. Failure scenarios
The engine-level scenarios live in `tests/integration/test_failures.py`, and the committed run configs in `configs/runs/{overload,outage}.json`.

The link scenarios live in `tests/integration/test_remote_link.py`. They use the mock board's `tamper` hook, and each one also checks that `output.csv` equals the PC-only run. Further link scenarios there:
- an error reply;
- a board reboot (`unknown_config`, then a reconfigure);
- a parity mismatch;
- a stale `seq`;
- a breaker that closes again after a probe.

| Scenario | Setup | Expected |
|---|---|---|
| Overload | 200% of nominal rate for 30 min | Run ends within the guards; retries and bounces > 0 for capacity-blind baselines; `marginal_cost` relaxations counted; checker passes |
| Car out of service | One car out for 10 min mid-peak | Riders evacuated and retried; waiting passengers retried; no lost passenger; car eligible again after the window |
| All eligible cars out | Restricted car out, request only it can serve | Request assigned to the car whose outage ends first; served after the window |
| Link timeout | Mock board delays the calls with seq 10, 20, … past both tries, and seq 5, 15, … past the first try only | Fallbacks counted with reason `timeout`; a reply that only misses the first try is taken by the retry; results identical to the PC-only run |
| Link drop | Mock board killed mid-run | Breaker opens; run completes; summary shows fallbacks |
| Invalid board answer | Mock answers a car that does not serve `src` | Rejected; fallback with reason `invalid_answer`; mismatch counted |
| Guard breach | Pathological config (capacity 1, huge load), small horizon | Run ends with `drained: false` and reason; exit code documented; no hang |

## 6. Mutation testing
- **Mull** runs on the C++ core with the doctest and differential suites. **mutmut** runs on the Python simulator and checker.
- The `mutation.yml` CI job runs on manual trigger and weekly, on Linux. The score is written below by `elevsim report`, and surviving mutants are triaged in card C14.

<!-- BEGIN GENERATED:mutation -->
_Not run yet (card C14)._
<!-- END GENERATED:mutation -->

## 7. Coverage
- Gate: ≥ 85% line and branch coverage on `src/`. Firmware glue, the serial transport and the GUI are omitted.
- Goal for `src/elevcore`: ≥ 95%.
