# Testing strategy (spec item 9)

Rule: **every change comes with tests, written first (TDD).** No module is merged without its tests, and CI must be green on Linux and Windows (ADR-0015).

## 1. Levels

| Level | Where | What | Runs |
|---|---|---|---|
| Unit | `tests/unit/` | One module at a time: contract I/O and §13 rules, ms parse/format, motion tables, route phases, strategies, protocol handler, checker rules, metrics | every push |
| Property | `tests/property/` | Hypothesis-generated buildings, cars and requests; invariants in §2 | every push |
| Golden | `tests/golden/` | Byte-exact `output.csv` for the contract example (std = 0), the hand-solved scenario ([ALGORITHM §6](ALGORITHM.md#6-hand-solved-scenario-golden-test-testsgoldenhand_4x2)) and one scenario per baseline. Golden runs (`tests/golden/runs/`) also pin the trace and the run counters, for the hand scenario, an outage with evacuations and a non-zero boarding spread, and a full-car crowd that bounces | every push, both OS |
| Integration | `tests/integration/` | Simulator + `RemoteAllocator` through `LoopbackTransport` and the mock board (TCP on localhost); fault injection: timeouts, disconnects, invalid answers; paired experiments (same file per cell, results independent of the process pool) | every push |
| End-to-end | `tests/e2e/` | CLI: `generate → simulate → check → metrics`; exit codes; the checker runs inside `simulate` | every push |
| C++ unit | `core/tests/` (doctest, CTest) | Codec, route phases, strategies, protocol errors; ASan/UBSan on Linux | every push |
| Differential + parity | `tests/parity/`, `tests/reference/` | Golden vectors from the Python reference must match the C++ core via ctypes and via `elevcore_host`: the hand scenario, the example building, and a crowd with full cars and a car out of service; every strategy except the two ablations on the example building. Hypothesis feeds random snapshots to both | every push (`core.yml`) |
| Architecture | `tests/arch/` | Dependency direction (Python reaches the core only via `corelib`); C++ core source lint (no `float`/`double`/`long`, no unordered iteration); contract frozen (schema == contract block, pinned sha256) | every push |
| Performance | `tests/perf/` | NFR-02 (10,000 requests, 30 floors, 8 cars) every push; NFR-03 (1,000 paired runs × 500 requests in a process pool) opt-in with `-m slow` | every push / manual |
| Hardware | `tests/hardware/` (`-m hardware`) | Parity on the real board over USB and WiFi; round-trip timing | manual, when the board is present |
| Mutation | `tests/mutation/core.py` on `core/src`; mutmut on `sim/engine.py` and `check.py` | Scores and survivors in §6 | manual + weekly CI (Linux) |
| GUI | `gui/tests/*.test.js` (`node --test`) | CSV parsing, position interpolation | every push |
| Explain | `tests/unit/test_explain.py`, `gui/tests/lib.test.js` | `elevsim explain` and the viewer's journey and cost table agree on the same shipped runs (a bounce with a retry, a plain trip) | every push |
| Capacity | `tests/unit/test_capacity.py` | The people-in-system signal across retry chains, growth as a share of arrivals, the majority rule, the bracket-and-bisect search on a fake probe (limits below, near and far above the nominal rate), the spec schema, and a deterministic end-to-end search (ADR-0017). What-if: each variant building differs from the base only in its stated change, what-if specs are checked, and `elevsim whatif` gives the same file with one or two workers | every push |
| Live, browser core | `gui/tests/core.test.js` | `elevcore.wasm` carries the ABI and the hash of the current core sources, answers every golden vector with the reference's car and costs, retries a reply larger than its buffer, and survives memory growth (ADR-0018) | every push (CI builds the module) |
| Live, browser engine | `gui/tests/engine.test.js` | Byte-identical `output.csv` and `trace.jsonl` to Python on every recorded scenario and method in `gui/runs/`, the golden runs (rows, trace, counters) and every hand-solved and contract-example golden; a run stepped in slices equals the run in one go | every push |
| Live, random streams | `gui/tests/gen.test.js`, `tests/live/test_vectors.py` | MT19937, `random()` and `choice()` bit for bit; boarding milliseconds over 1,000,000 draws and about 957,000 generated requests equal the committed Python vectors, which pytest rebuilds on every CI platform; the viewer's generated scenarios come out the same; the endless stream equals `generate()` cut anywhere | every push |
| Live, sessions | `gui/tests/live.test.js`, `tests/live/test_replay.py`, `tests/live/test_wasm_build.py` | A session with passengers, outages (one repaired) and a rate change equals one batch run of its final inputs for ours and the baseline; nothing shown before an edit changes; the last car in service cannot be broken; the committed export replays byte for byte under `elevsim replay`, and a changed row is reported; frame cost on the 6-car office with a comparison (p95 under 16 ms); one pinned emsdk image, every C ABI function exported | every push |
| Live, browser | `scripts/smoke.py` | Headless Chrome opens the Live tab with a comparison and a car out of service: the clock runs, passengers arrive, both methods show numbers. Then a run the retry guard ends: the clock stops there, play is disabled, Start over is offered. Then a run past capacity: it stops at the page's overload cap with its banner. No script error in any. Each page is read over the DevTools protocol once its numbers are on screen (at most 90 s), not at a fixed moment | every push (GUI job) |
| Report | `tests/unit/test_report.py` | `elevsim report` replaces only the text between markers; the deliverables map links existing files only; the output is deterministic; the committed README sections, docs/CAPACITY.md, `gui/evidence.json` and the charts equal a fresh render; the experiment results carry the current core hash; the viewer runs rebuild byte for byte; the C13 tables (wins against every baseline per cell, tail and cost averaged over paired cells only, identical-cell count) on hand-made cells; the C16 capacity tables, the what-if changes and each findings sentence on hand-made limits, and the curves chart | every push |

## 2. Invariants, checked on every output
`elevsim.check.check_run` implements these. It runs **at the end of every CLI run**, not only in tests, and the CLI exits non-zero with the first violation.

1. The header is exactly `request_id,time_s,src,dst,elevator_id,event,floor`, and every row is valid against `OutputCsvRow`.
2. Every input request has exactly one ASSIGN, with `time_s` equal to the request time (to 1 ms) and `floor` equal to `src`.
3. Each completed request has exactly three rows, in the order ASSIGN ≤ PICKUP ≤ DROPOFF, all with the same `elevator_id` and with floors `src`, `src`, `dst`.
4. Retry chains are well formed. `<id>-retry<k>` exists only if `<id>` (or `-retry<k−1>`) has no DROPOFF. The chain ends in a DROPOFF, unless the run reports `drained: false`.
5. The assigned car serves both `src` and `dst` (contract rule 8).
6. Capacity is never exceeded. Per-car occupancy is rebuilt from the PICKUP and DROPOFF rows; an evacuated rider leaves at the ASSIGN of their retry; at equal times DROPOFF is applied before PICKUP.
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
- **The C++ core** is mutated at the source by `tests/mutation/core.py`. Each mutant makes one change in `core/src`: a relational, equality or logical operator flipped, `+` and `-` swapped, a unary minus or `!` removed, `true` and `false` swapped, or an integer constant changed. A worker rebuilds the mutant in its own build folder. The doctest suite must fail, or else the Python suites that reach the core: goldens, the differential tests against `tests/reference`, the engine, failure and remote-parity tests. Mutants that do not compile are not counted.
- **Why not Mull.** Mull's runner sees only the doctest binary. The core's strongest tests drive it from Python through the C ABI (goldens, differential tests), so a source-level runner keeps them in the loop, and it needs no extra toolchain.
- **The Python simulator and checker** are mutated by mutmut (`[tool.mutmut]` in `pyproject.toml`), on Windows or Linux.
- **Equivalent mutants** change nothing a test could observe. Core ones are listed with their reason in `tests/mutation/equivalent.json`; Python lines carry `# pragma: no mutate` with the reason beside them.
- **Determinism.** Both runs set `HYPOTHESIS_PROFILE=mutation` (derandomized, no example database), so every mutant meets the same examples.
- **Run:** `python -m tests.mutation.core` (about 40 min with 8 workers); `mutmut run` then `python -m tests.mutation.python` (about 12 min on Windows, with `ELEVCORE_LIB` set to the absolute library path and `HYPOTHESIS_PROFILE=mutation`); then `elevsim report`. The `mutation.yml` job reruns both by hand and weekly with `--baseline`, so a survivor that the committed results do not list fails it.

<!-- BEGIN GENERATED:mutation -->
| Code | Tool | Mutants | Killed | Survived | Equivalent | Score |
|---|---|---|---|---|---|---|
| C++ core (`core/src`, 6 files) | `tests/mutation/core.py` | 412 | 316 | 35 | 24 | 90.0% |
| Simulator and checker (`sim/engine.py`, `check.py`) | mutmut 3.10.0 | 1268 | 1252 | 16 | 11 lines | 98.7% |

Core mutants that did not compile are left out (37). The doctest suite killed 275, the Python suites the other 41. Core `79fdc6dc2c55` (the current core). Equivalent core mutants and their reasons: [`tests/mutation/equivalent.json`](../tests/mutation/equivalent.json); equivalent Python lines carry `# pragma: no mutate` with the reason beside it.

Surviving mutants:

- `core/src/route.cpp:17` `>` → `>=`: `return (x > 0) - (x < 0);`
- `core/src/route.cpp:17` `<` → `<=`: `return (x > 0) - (x < 0);`
- `core/src/route.cpp:17` `0` → `1`: `return (x > 0) - (x < 0);`
- `core/src/route.cpp:53` `false` → `true`: `keep = keep || ahead(p.dst, s, dir, false);`
- `core/src/route.cpp:72` `<` → `<=`: `if (best == kNoStop || dir * (f - best) < 0) {`
- `core/src/route.cpp:72` `0` → `1`: `if (best == kNoStop || dir * (f - best) < 0) {`
- `core/src/route.cpp:77` `>` → `>=`: `if (far == kNoStop || dir * (f - far) > 0) {`
- `core/src/route.cpp:155` `-` → `+`: `const int32_t d = sign(p.dst - floor);`
- `core/src/route.cpp:156` `!=` → `==`: `return d != 0 ? d : kDirUp;`
- `core/src/route.cpp:156` `0` → `1`: `return d != 0 ? d : kDirUp;`
- `core/src/route.cpp:161` `0` → `1`: `return d != 0 ? d : kDirUp;`
- `core/src/route.cpp:170` `-` → `+`: `const int32_t d = std::min(abs32(target - a), abs32(f - a));`
- `core/src/route.cpp:171` `>=` → `>`: `if (d <= 0 || static_cast<size_t>(d) >= car.brake_ms.size()) {`
- `core/src/route.cpp:191` `1` → `0`: `out.drop_ms.assign(pax.size(), -1);`
- `core/src/route.cpp:193` `1` → `0`: `out.drop_stop.assign(pax.size(), -1);`
- `core/src/route.cpp:195` `||` → `&&`: `if ((!p.onboard && (p.src == p.dst || !car.serves(p.src))) || !car.serves(p.dst)) {`
- `core/src/route.cpp:195` `||` → `&&`: `if ((!p.onboard && (p.src == p.dst || !car.serves(p.src))) || !car.serves(p.dst)) {`
- `core/src/route.cpp:223` `!=` → `==`: `dir = dep != 0 ? dep : dir;`
- `core/src/route.cpp:223` `0` → `1`: `dir = dep != 0 ? dep : dir;`
- `core/src/route.cpp:224` `false` → `true`: `inclusive = false;`
- `core/src/route.cpp:233` `!=` → `==`: `dir = dep != 0 ? dep : dir;`
- `core/src/route.cpp:233` `0` → `1`: `dir = dep != 0 ? dep : dir;`
- `core/src/route.cpp:234` `false` → `true`: `inclusive = false;`
- `core/src/route.cpp:246` `false` → `true`: `int32_t cand = pl.next_stop(a, dir, false);`
- `core/src/route.cpp:253` `false` → `true`: `if (ahead(f, a, dir, false) && can_stop(car, a, t0, target, f, now_ms) &&`
- `core/src/route.cpp:254` `-` → `+`: `(cand == kNoStop || dir * (f - cand) < 0)) {`
- `core/src/route.cpp:254` `<` → `<=`: `(cand == kNoStop || dir * (f - cand) < 0)) {`
- `core/src/route.cpp:254` `0` → `1`: `(cand == kNoStop || dir * (f - cand) < 0)) {`
- `core/src/strategies.cpp:46` `<` → `<=`: `for (int32_t k = from; k >= 0 && k < to; ++k) {`
- `core/src/strategies.cpp:48` `>` → `>=`: `over_capacity || with.stops[static_cast<size_t>(k)].load_after > car.capacity;`
- `core/src/strategies.cpp:56` `<` → `<=`: `return a.cost_ms < b.cost_ms;`
- `core/src/strategies.cpp:58` `!=` → `==`: `if (a.pickup_eta_ms != b.pickup_eta_ms) {`
- `core/src/strategies.cpp:59` `<` → `<=`: `return a.pickup_eta_ms < b.pickup_eta_ms;`
- `core/src/strategies.cpp:61` `<` → `<=`: `return ia < ib;`
- `core/src/strategies.cpp:81` `<` → `<=`: `if (best_out < 0 || snaps[u].t_ms < snaps[static_cast<size_t>(best_out)].t_ms) {`
- `elevsim.sim.engine.xǁCarǁsnapshot__mutmut_1`
- `elevsim.sim.engine.xǁSimulatorǁ_board_late__mutmut_9`
- `elevsim.sim.engine.xǁSimulatorǁ_go__mutmut_18`
- `elevsim.sim.engine.xǁSimulatorǁ_go__mutmut_23`
- `elevsim.sim.engine.xǁSimulatorǁ_on_call__mutmut_104`
- `elevsim.sim.engine.xǁSimulatorǁ_on_doors_opened__mutmut_111`
- `elevsim.sim.engine.xǁSimulatorǁ_on_doors_opened__mutmut_112`
- `elevsim.sim.engine.xǁSimulatorǁ_on_doors_opened__mutmut_113`
- `elevsim.sim.engine.xǁSimulatorǁ_on_doors_opened__mutmut_115`
- `elevsim.sim.engine.xǁSimulatorǁ_on_outage_end__mutmut_10`
- `elevsim.sim.engine.xǁSimulatorǁ_on_outage_start__mutmut_29`
- `elevsim.sim.engine.xǁSimulatorǁ_push__mutmut_1`
- `elevsim.sim.engine.xǁSimulatorǁrun__mutmut_136`
- `elevsim.sim.engine.xǁSimulatorǁrun__mutmut_39`
- `elevsim.sim.engine.xǁSimulatorǁrun__mutmut_42`
- `elevsim.sim.engine.xǁSimulatorǁrun__mutmut_54`
<!-- END GENERATED:mutation -->

## 7. Coverage
- Gate: ≥ 85% line and branch coverage on `src/`. Firmware glue, the serial transport and the GUI are omitted.
- Goal for `src/elevcore`: ≥ 95%.
