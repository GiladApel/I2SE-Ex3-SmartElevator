# Roadmap — sprints and session cards

Scrum-style, solo. Each **phase** ends in a submittable tagged release in which all 12 spec items are present at some level and CI is green.

Each **card** is sized for one Claude Code session and follows the same loop:
- branch `feat/cNN-slug`;
- tests first;
- PR, merged when CI is green;
- a 3-line summary, then the next card.

## Sprints

| Sprint | Dates | Goal | Cards | Release |
|---|---|---|---|---|
| 1 | Dec 15–18 | Repository, plan, walking skeleton, MicroPython proof, real routing and engine | Step 0, Step 1, C1–C4 | — |
| 2 | Dec 19–24 | Allocation, checker, failures, experiments, hardware path, GUI, results | C5–C11 | **`v0.1.0` (Phase 1)** |
| HW | when the board arrives | Real board over USB and WiFi | HW | patch tag |
| 3 | Dec 25–31 [ASSUMPTION] | Quality and explanation | C12–C14 | `v0.2.0` (Phase 2) |
| 4 | Jan 1–7 [ASSUMPTION] | Capacity and what-if, optional items | C15–C17 | `v0.3.0` (Phase 3) |

**Slip rule:** if Sprint 2 slips, C10 moves into C12 (Phase 2) first. C8 and C9 (parity) are never cut.

**Definition of Done for every card:**
- `ruff` and `mypy --strict` are clean;
- the new tests were written first and pass;
- coverage is ≥ 85%;
- CI is green on Linux and Windows (plus the MicroPython job once it exists);
- the docs touched by the card are updated;
- no number is typed by hand into results.

---

## Phase 1

### C1 — Walking skeleton
- **Goal.** `elevsim generate → simulate → check → metrics` runs end to end on the contract example and on 50 random requests. In this version each car carries one passenger at a time in FIFO order, and `round_robin` allocates.
- **Read.** `docs/CONTRACT.md`, the contract schema, DESIGN §4/§8, ADR 0001/0002/0009.
- **Create.**
  - Project and CI: `pyproject.toml`, `.pre-commit-config.yaml`, `.github/workflows/ci.yml`.
  - Core and PC code: `src/elevcore/{__init__,model,route}.py` (v0), `src/elevsim/{__init__,contract,motion,gen,check,metrics,cli}.py`, `src/elevsim/sim/engine.py` (v0), `src/elevsim/alloc.py` (`RoundRobin`).
  - Data: `configs/buildings/{example.config.json,example_std0.json,hand_4x2.json}`.
  - Tests: `tests/{unit,golden,e2e,arch}/…`.
- **Tests first.**
  - Contract example with std = 0 gives 3.100 / 5.100 / 22.217, which rounds to the contract's 22.22.
  - One negative test per contract §13 rule (8), plus extra-key rejection.
  - `travel_ms` for 7 floors is 11417 and for 1 floor 3651; the triangle/trapezoid boundary.
  - `parse_ms` and `format_ms` round-trip; the requests sort rule; header strictness.
  - The checker rejects hand-broken outputs: a missing PICKUP, wrong order, a wrong floor.
  - Two runs produce identical bytes.
  - Architecture test: no imports or floats in `elevcore`; contract frozen.
- **DoD.** Card DoD; README map started.
- **Next.** C2.

### C2 — MicroPython parity spike and harness
- **Goal.** Prove Option A. `elevcore` runs under the MicroPython Unix port and gives output identical to CPython on golden vectors. Record go/no-go and the confirmed allowed and forbidden features in ADR-0003.
- **Read.** ADR-0003/0011, `src/elevcore/*`.
- **Create.**
  - `scripts/build_micropython.sh`: pinned tag; runs in WSL locally and on Ubuntu in CI. This may install `build-essential` in WSL [DECISION].
  - `src/elevcore/protocol.py` (v0: `hello`, `allocate` stub over the v0 route).
  - `firmware/stdio_main.py` (NDJSON over stdin/stdout).
  - `src/elevsim/transport/{base,loopback,subprocess}.py`.
  - `tests/parity/{vectors/,test_micropython_parity.py}`.
  - `.github/workflows/micropython.yml`.
- **Tests first.**
  - Parity on the vectors. Locally the test skips if the binary is missing; in CI it is required.
  - A loopback round trip validated against `protocol.schema.json`.
  - The AST rules updated with what the spike finds: annotations, dict order, int sizes.
- **DoD.** Card DoD; the MicroPython job is green; ADR-0003 is updated, or the switch to Option B is planned.
- **Next.** C3.

### C3 — Sweep routing and prediction in the core
- **Goal.** `route.plan(car, snap, now, extra)` returns ordered stops plus predicted pickup and drop-off ms for every passenger, and the load on each segment. It covers:
  - phases A, turnaround, B and C;
  - the departure direction;
  - brake-point retargeting;
  - a car that is mid-dwell or closing.
- **Read.** ADR-0004/0006, ALGORITHM §3.
- **Create.** `src/elevcore/route.py`, `src/elevcore/model.py` (full snapshot codec), `tests/unit/test_route_*.py`, `tests/property/test_route_props.py`.
- **Tests first.**
  - Hand cases: an idle car; extending and shortening within the brake window; a stop past the brake point moving to the next sweep; a turnaround; merged stops; the R1 and R2 plans from ALGORITHM §6.
  - Properties:
    - each task appears exactly once;
    - pickup comes before drop-off;
    - no passenger rides away from their `dst`;
    - stops are only on served floors;
    - predicted times never decrease;
    - adding a passenger never makes an existing drop-off earlier.
- **DoD.** Card DoD; `route.py` coverage ≥ 95%; parity vectors extended; MicroPython job green.
- **Next.** C4.

### C4 — Full simulation engine
- **Goal.** The engine runs the real car state machine (DESIGN §4):
  - several passengers per stop, alight first then board;
  - the boarding window;
  - boarding draws (ADR-0009);
  - retargeting with event cancellation;
  - capacity bounce and retries (ADR-0008);
  - guards;
  - trace records, including contract `ElevatorState`.
- **Read.** DESIGN §4, ADR 0006/0008/0009/0013.
- **Create.** `src/elevsim/sim/{engine,car,events}.py`, `src/elevsim/trace.py`, `schemas/trace.schema.json` (finalized).
- **Tests first.**
  - Hand timelines: a late boarder, a reopen while closing, a bounce at capacity 1.
  - Retry ids and inherited draws.
  - Every `ElevatorState` is schema-valid.
  - Guards end a pathological run with `drained: false`.
  - Engine properties: no row before its ASSIGN; occupancy never above capacity.
- **DoD.** Card DoD; contract example golden still exact.
- **Next.** C5.

### C5 — Allocators and the hand-solved golden
- **Goal.** `strategies.allocate` with `marginal_cost`, `selfish`, `no_capacity_filter`, `look_eta` and `nearest_car`; `LocalAllocator`; decision records in the trace.
- **Read.** ADR-0005, ALGORITHM §4–6.
- **Create.** `src/elevcore/strategies.py`, `src/elevsim/alloc.py` (`LocalAllocator`), `tests/golden/hand_4x2/*` (one golden per strategy), `tests/unit/test_strategies.py`.
- **Tests first.**
  - ALGORITHM §6 exactly. R2 goes to B under `marginal_cost` and to A under `selfish`, `nearest_car` and `look_eta`. Totals are 17 s and 24 s.
  - Capacity variant: A with capacity 1 is filtered out.
  - Ties, in each of the three tie-break keys.
  - The relaxed capacity filter is flagged.
  - Every candidate's filter reason.
- **DoD.** Card DoD; ALGORITHM §6 matches the goldens byte for byte.
- **Next.** C6.

### C6 — Complete checker and failure scenarios
- **Goal.** The checker implements all invariants (TESTING §2), runs at the end of every `simulate`, and the CLI exits non-zero on a violation. Overload and outage policies (ADR-0010) work.
- **Read.** TESTING §2 and §5, ADR-0008/0010.
- **Create.** `src/elevsim/check.py` (full), `src/elevsim/sim/outage.py`, `configs/runs/{overload,outage}.json`, `tests/integration/test_failures.py`.
- **Tests first.**
  - One broken-output test per invariant.
  - Outage evacuation and re-calls.
  - All eligible cars out of service.
  - Overload ends within the guards with the checker passing.
- **DoD.** Card DoD; the failure-scenario table in TESTING §5 is all green.
- **Next.** C7.

### C7 — Traffic profiles and the experiment runner
- **Goal.** The generator supports the four profiles with Poisson arrivals, with rates taken from `occupants`. The run-config schema is final. `elevsim compare` runs paired cells in a process pool and reports win counts, sign-test p-values and the ablation. A benchmark checks NFR-02/03.
- **Read.** ADR-0016, SRS NFRs.
- **Create.** `configs/traffic/*.json`, `configs/experiments/phase1.json`, `src/elevsim/experiments/{paired,stats}.py`, `schemas/run-config.schema.json` (final), `tests/unit/test_gen_profiles.py`, `tests/perf/test_benchmark.py`.
- **Tests first.**
  - Profile shares within a tolerance.
  - Generator determinism.
  - Pairing uses the same file for every method.
  - Sign test against hand values.
  - Results are independent of the process-pool order.
- **DoD.** Card DoD; benchmark numbers recorded.
- **Next.** C8.

### C8 — Protocol v1, transports, mock board, remote allocator
- **Goal.**
  - The full protocol (ADR-0011): `configure` and `config_id`.
  - `TcpTransport` and `SerialTransport`; a mock board server.
  - `RemoteAllocator` with timeouts, retry, circuit breaker and fallback, which always computes the local result too for parity.
  - An `elevsim parity` report.
- **Read.** ADR-0011/0012, DESIGN §3 and §6.2.
- **Create.** `src/elevcore/protocol.py` (v1), `src/elevsim/transport/{tcp,serial,mockboard}.py`, `src/elevsim/alloc.py` (`RemoteAllocator`), `src/elevsim/parity.py`, `schemas/protocol.schema.json` (final), `tests/integration/test_remote_*.py`.
- **Tests first.** Fault injection (TESTING §5: timeout, drop, invalid answer); stale `seq` dropped; `unknown_config` triggers reconfigure; the parity report format.
- **DoD.** Card DoD; parity shows 0 mismatches across local, loopback, mock and MicroPython.
- **Next.** C9.

### C9 — Firmware and Wokwi
- **Goal.** MicroPython firmware with a WiFi TCP server (mDNS `elevcore`) and a serial fallback loop; `secrets.example.py`; a flash script; a flashing guide; a Wokwi project. Run the parity report against Wokwi.
- **Read.** ADR-0012, DESIGN §2 and §10.
- **Create.** `firmware/{main.py,net.py,secrets.example.py}`, `scripts/flash.{bat,sh}`, `firmware/wokwi/{diagram.json,wokwi.toml}`, `docs/FLASHING.md`.
- **Tests first.** The firmware dispatch loop is tested under CPython with fake sockets and stdin. `core_hash` is computed consistently.
- **DoD.** Card DoD; the Wokwi parity report is committed in `results/parity/`. If the Wokwi networking route fails, the reason is documented and the card closes on the mock and MicroPython parity.
- **Next.** C10.

### C10 — Minimal replay GUI
- **Goal.** A minimal viewer (`gui/index.html`, classic scripts). It loads `output.csv` and `trace.jsonl` through a file picker or drag-and-drop and shows shafts, cars, doors and load, with play, pause, speed and a time slider.
- **Read.** ADR-0014, the trace schema.
- **Create.** `gui/{index.html,lib.js,viewer.js,style.css}`, `gui/tests/lib.test.js`.
- **Tests first.** `node --test`: CSV parsing; trapezoid interpolation matches the table times at both endpoints.
- **DoD.** Card DoD; a screenshot in the README; Node tests in CI.
- **Next.** C11.

### C11 — Results pipeline, scripts, README, release
- **Goal.** `elevsim report` regenerates the tables, the charts (matplotlib), the README generated sections and the deliverables map. Add the one-click scripts and the README in its final structure. Tag **`v0.1.0`**.
- **Read.** README outline, ADR-0016.
- **Create.** `src/elevsim/report/*.py`, `scripts/{setup,demo,test}.{bat,sh}`, `results/` summaries, the README.
- **Tests first.** Generated sections replace only the text between markers; the deliverables map lists existing files only; the report is deterministic.
- **DoD.** Card DoD; `scripts/demo` works on a clean Windows checkout; release notes; tag.
- **Next.** HW (when the board is present), otherwise C12.

### HW — Real board (does not block any other card)
- **Goal.** Flash the board. Run parity over USB and over WiFi through a phone hotspot. Measure the round trip and `compute_us` (median, max). Rehearse the demo with a mid-run unplug to show the fallback.
- **Create.** `results/parity/board_{usb,wifi}.md` and the README numbers, both via the report.
- **DoD.** 0 mismatches; numbers generated; a patch tag.

## Phase 2

### C12 — Full GUI and `explain`
- **Goal.** A per-car timeline. Selecting a passenger shows their decision trace (candidates, ETA, own time, delay to others, cost, filter reason). `elevsim explain <run> <request_id>` prints the same table.
- **Tests first.** `explain` output on the hand scenario; GUI lookups in the Node tests.
- **Next.** C13.

### C13 — Evaluation across profiles and loads
- **Goal.** The full paired grid (4 profiles × 4 loads × R seeds) plus failure cells. Win-count and ablation tables, tail metrics, and the trade-off discussion in the README conclusion. Recheck the references.
- **Next.** C14.

### C14 — Mutation testing
- **Goal.** A `mutmut` CI job (manual and weekly, Linux). Triage the surviving mutants and add tests. The score is written into TESTING §6 by the report. Tag **`v0.2.0`**.
- **Next.** C15.

## Phase 3

### C15 — Capacity engine
- **Goal.** ADR-0017 sets the divergence criterion. Candidate: the people-in-system count over the second half of the arrival window does not trend up (slope test), across R seeds by majority. Bisection over the arrival rate finds each profile's sustainable maximum to ±2%.
- **Next.** C16.

### C16 — What-if analysis and `CAPACITY.md`
- **Goal.** What-if variants as schema-valid contract JSON files in `configs/buildings/whatif_*.json`: +1 car, an express car, speed +25%, capacity +25%. Capacity curves and the what-if table are generated into `CAPACITY.md`. The README main story section. Tag **`v0.3.0`**.
- **Next.** C17.

### C17 — Optional
- GUI comparison mode (two runs, a shared clock, running totals) published on GitHub Pages.
- An idle-car parking variant, evaluated with and without parking.
- `elevsim export-class` for the class repository.
