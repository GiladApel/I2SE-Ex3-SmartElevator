# Roadmap — sprints and session cards

Scrum-style, solo. Each **phase** ends in a submittable tagged release in which all 12 spec items are present at some level and CI is green.

Each **card** is sized for one Claude Code session and follows the same loop:
- branch `feat/cNN-slug`;
- tests first;
- PR, merged when CI is green;
- a 3-line summary, then the next card.

> **Change 2026-12-15 (owner decision): Option B.** The shared allocation core is written in **C++** (`core/`). The same source is compiled for the PC (a shared library loaded by Python through a C ABI) and for the ESP32 (PlatformIO). Python keeps the simulator, generator, checker, experiments, reports and GUI. A test-only Python reference (`tests/reference/`) checks the C++ core. See [ADR-0003](adr/0003-shared-cpp-core.md). Estimated cost: about +3 sessions over Phases 1–2, of which about +2.5 fall in Phase 1.

## Sprints

| Sprint | Dates | Goal | Cards | Release |
|---|---|---|---|---|
| 1 | Dec 15–18 | Repository, plan, walking skeleton, C++ core spike, routing in the core | Step 0, Step 1, C1 ✅, C2 ✅, C3 ✅ | — |
| 2 | Dec 19–24 | Engine, allocation, checker, failures, experiments, hardware path, GUI, results | C4 ✅, C5 ✅, C6 ✅, C7 ✅, C8 ✅, C9 ✅, C10 ✅, C10b ✅, C11 ✅ | **`v0.1.0` (Phase 1)** |
| HW | when the board arrives | Real board over USB and WiFi | HW | patch tag |
| 3 | Dec 25–31 [ASSUMPTION] | Quality and explanation | C12–C14 | `v0.2.0` (Phase 2) |
| 4 | Jan 1–7 [ASSUMPTION] | Capacity and what-if, optional items | C15–C17 | `v0.3.0` (Phase 3) |

**Slip rule (unchanged):** if Sprint 2 slips, C10 (minimal GUI) moves into C12 (Phase 2) first. C8 and C9 (parity) are never cut. With Option B, Sprint 2 holds 8 cards in 6 days (C4 moved in from Sprint 1), so the slip rule is now **likely** to trigger.

**Definition of Done for every card:**
- Python: `ruff` and `mypy --strict` clean; coverage ≥ 85% on `src/`.
- C++ (from C2 on): builds with `-Wall -Wextra -Werror` (MSVC `/W4 /WX`); clang-format clean; doctest suite green; ASan/UBSan green on Linux; coverage ≥ 85% on `core/` (gcovr).
- The new tests were written first and pass.
- CI is green on Linux and Windows, including the core and firmware jobs once they exist.
- The docs touched by the card are updated.
- No number is typed by hand into results.

---

## Phase 1

### C1 — Walking skeleton ✅ (PR #2)
`elevsim generate → simulate → check → metrics` runs end to end. The engine is v0 (FIFO, one passenger at a time, `round_robin`). Goldens: the contract example (22.217) and `hand_4x2`. CI runs on Ubuntu (3.12, 3.14) and Windows (3.14), and the output hash is identical across all three.

### C2 — C++ core spike: PC build, binding, ESP32 build, golden parity ✅ (PR #4)
- **Goal.** Prove Option B end to end with the smallest real core.
  - **Port to C++.** `model` (static car, snapshot codec), `route` v0 (`next_stop_fifo`), `strategies` (`nearest_car`) and `protocol` v1 (`hello`, `configure`, `allocate`; ArduinoJson 7).
  - **PC build.** A shared library `elevcore` with a C ABI (`elevcore_handle`, `elevcore_core_hash`), plus a native stdio host `elevcore_host`.
  - **Python binding.** `elevsim.corelib` (ctypes). The engine calls the C++ `next_stop_fifo` through it, and `LoopbackTransport` calls `elevcore_handle`.
  - **Board build.** `firmware/` (PlatformIO, `esp32dev`, Arduino) builds the same core with a serial NDJSON loop.
  - **Reference.** The C1 Python `elevcore` moves to `tests/reference/` as the oracle. It generates the golden vectors (`tests/parity/vectors/*.json`), and the C++ core must match them on Windows and Linux.
- **Read.** ADR-0003/0011/0012, DESIGN §3/§10.
- **Create.**
  - `core/{CMakeLists.txt,library.json,include/elevcore/*.hpp,src/*.cpp,capi/elevcore_c.cpp,host/main.cpp,tests/*.cpp}`, `CMakePresets.json`, `.clang-format`.
  - `firmware/{platformio.ini,src/main.cpp,include/secrets.example.h}`.
  - `src/elevsim/{corelib.py,transport/{base,loopback,process}.py}`.
  - `tests/reference/*`, `tests/parity/{vectors/,test_golden_vectors.py,test_differential.py,test_host_loop.py}`.
  - `scripts/build_core.{bat,sh}`, `.github/workflows/core.yml`.
- **Tests first.**
  - doctest unit tests of the codec, `nearest_car`, `next_stop_fifo` and each protocol error.
  - Golden vectors: reference == C++ (ctypes) == `elevcore_host` (pipe), byte-identical replies except `compute_us`.
  - A hypothesis differential test on random snapshots.
  - The C1 goldens still pass with the engine calling the C++ core.
  - A source-lint test for the core: no `float`/`double`/`long`, no `unordered_` iteration, no `std::sort` without a key comment.
  - The architecture test is updated: `elevsim` reaches the core only through `corelib`.
- **DoD.**
  - Card DoD.
  - `core.yml` green: MSVC on Windows; GCC and Clang with sanitizers on Linux; `pio run -e esp32dev`.
  - ADR-0003 records the firmware size and free heap.
  - The fallback (ESP-IDF instead of Arduino) is decided if the PlatformIO build fails.
- **Next.** C3.

### C3 — Sweep routing and prediction in the core (C++) ✅ (PR #5)
- **Goal.** `route::plan(car, snap, now, extra)` in C++ returns ordered stops, predicted pickup and drop-off ms for every passenger, and the load on each segment. It covers phases A, turnaround, B and C; the departure direction; brake-point retargeting; and a car mid-dwell or closing. The same logic is transcribed into the Python reference.
- **Read.** ADR-0004/0006, ALGORITHM §3.
- **Create.** `core/{include/elevcore/route.hpp,src/route.cpp,tests/test_route.cpp}`, `tests/reference/route.py`, `tests/parity/test_route_differential.py`.
- **Tests first.**
  - Hand cases in doctest: an idle car; extending and shortening within the brake window; a stop past the brake point moving to the next sweep; a turnaround; merged stops; the R1/R2 plans from ALGORITHM §6.
  - Properties (hypothesis against C++ via ctypes):
    - each task appears exactly once;
    - pickup comes before drop-off;
    - no passenger rides away from their `dst`;
    - stops are only on served floors;
    - predicted times never decrease;
    - adding a passenger never makes an existing drop-off earlier.
  - Differential: C++ == reference on random snapshots.
- **DoD.** Card DoD; `route.cpp` coverage ≥ 95%; golden vectors extended; the firmware still builds.
- **Next.** C4.

### C4 — Full simulation engine (Python, calls the C++ route) ✅ (PR #6)
- **Goal.** The engine runs the real car state machine (DESIGN §4):
  - several passengers per stop, alight first then board;
  - the boarding window;
  - boarding draws (ADR-0009);
  - retargeting with event cancellation;
  - capacity bounce and retries (ADR-0008);
  - guards;
  - trace records, including contract `ElevatorState`.

  Next stops always come from the C++ `route::plan`. If profiling shows JSON per call is too slow for NFR-02, add the typed C ABI fast path (`elevcore_plan`).
- **Read.** DESIGN §4, ADR 0006/0008/0009/0013.
- **Create.** `src/elevsim/sim/{engine,car,events}.py`, `src/elevsim/trace.py`, `schemas/trace.schema.json` (finalized); `core/capi` fast path if needed.
- **Tests first.**
  - Hand timelines: a late boarder, a reopen while closing, a bounce at capacity 1.
  - Retry ids and inherited draws.
  - Every `ElevatorState` is schema-valid.
  - Guards end a pathological run with `drained: false`.
  - Engine properties: no row before its ASSIGN; occupancy never above capacity.
  - A benchmark checks NFR-02.
- **DoD.** Card DoD; the contract example golden still exact.
- **Next.** C5.

### C5 — Allocators and the hand-solved golden (C++) ✅ (PR #7)
- **Goal.** `strategies::allocate` in C++ with `marginal_cost`, `selfish`, `no_capacity_filter`, `look_eta` and `nearest_car`, transcribed into the reference. `LocalAllocator` calls the core through `corelib`. Decision records go into the trace.
- **Read.** ADR-0005, ALGORITHM §4–6.
- **Create.** `core/{include/elevcore/strategies.hpp,src/strategies.cpp,tests/test_strategies.cpp}`, `tests/reference/strategies.py`, `src/elevsim/alloc.py` (`LocalAllocator`), `tests/golden/hand_4x2/*` (one golden per strategy).
- **Tests first.**
  - ALGORITHM §6 exactly. R2 goes to B under `marginal_cost` and to A under `selfish`, `nearest_car` and `look_eta`. Totals are 17 s and 24 s.
  - Capacity variant: A with capacity 1 is filtered out.
  - Ties, in each of the three keys.
  - The relaxed capacity filter is flagged.
  - Filter reasons.
  - Differential: C++ == reference.
- **DoD.** Card DoD; ALGORITHM §6 matches the goldens byte for byte.
- **Next.** C6.

### C6 — Complete checker and failure scenarios ✅ (PR #8)
- **Goal.** The checker implements all invariants (TESTING §2), runs at the end of every `simulate`, and the CLI exits non-zero on a violation. Overload and outage policies (ADR-0010) work.
- **Read.** TESTING §2 and §5, ADR-0008/0010.
- **Create.** `src/elevsim/check.py` (full), `src/elevsim/sim/outage.py`, `configs/runs/{overload,outage}.json`, `tests/integration/test_failures.py`.
- **Tests first.** One broken-output test per invariant; outage evacuation and re-calls; all eligible cars out of service; overload ends within the guards with the checker passing.
- **DoD.** Card DoD; the failure-scenario table in TESTING §5 is all green.
- **Next.** C7.

### C7 — Traffic profiles and the experiment runner ✅ (PR #9)
- **Delivered.**
  - Traffic: `src/elevsim/traffic.py`, `configs/traffic/*.json`, `elevsim generate --traffic P --load L`.
  - Experiments: `src/elevsim/experiments/{paired,stats}.py`, `elevsim compare`, the benchmark building `office_21f_6c`, and `configs/experiments/{phase1,smoke,outage}.json`.
  - Schemas: `$defs/Experiment` in the run-config schema, `$defs/Comparison` in the summary schema.
  - Results: `results/experiments/{phase1,outage}/`.
- **Fixed on the way:** the checker rejected a run stopped by a guard before later calls had arrived.
- **Results:** see ADR-0016 → Results.
  - `marginal_cost` won 79–80 of 80 cells against every baseline on the mean, and 80 of 80 on p95.
  - NFR-03: 38.8 s for 1,000 × 502 requests on 16 workers.
  - At 200% load the capacity filter first lost 10 of 10 down-peak and up-peak cells to `no_capacity_filter`. It is now bounded to one wasted stop (`fix/capacity-filter`), and the ablation is a draw on the mean and a win on p95.
- **Goal.**
  - The generator supports the four profiles with Poisson arrivals and rates from `occupants`.
  - The run-config schema is final.
  - `elevsim compare` runs paired cells in a process pool, where each worker loads the core library itself, and reports win counts, sign-test p-values and the ablation.
  - A benchmark checks NFR-03.
- **Read.** ADR-0016, SRS NFRs.
- **Create.** `configs/traffic/*.json`, `configs/experiments/phase1.json`, `src/elevsim/experiments/{paired,stats}.py`, `schemas/run-config.schema.json` (final), `tests/unit/test_gen_profiles.py`, `tests/perf/test_benchmark.py`.
- **Tests first.** Profile shares within a tolerance; generator determinism; pairing uses the same file for every method; sign test against hand values; results independent of the pool order.
- **DoD.** Card DoD; benchmark numbers recorded.
- **Next.** C8.

### C8 — Remote path: transports, mock board, remote allocator, parity report ✅ (PR #11)
- **Delivered.**
  - Transports: `src/elevsim/transport/{tcp,serial,mockboard}.py` and `open_transport(uri)`.
  - `RemoteAllocator` in `src/elevsim/alloc.py`, plus `elevsim simulate --remote URI` and the run-config `remote` section.
  - `src/elevsim/parity.py`, plus `elevsim parity` and `elevsim board serve-mock|ping`.
  - Schemas: `schemas/protocol.schema.json` is final, and `summary.schema.json` gains `$defs/Parity`.
  - Tests: `tests/integration/test_remote_{link,parity}.py`.
- **Parity:** the reference, local, loopback, host and mock targets all agree; the reference is included through a test-side target, because `src/` may not import it. `results/parity/` holds the reports for the small, medium and overload request files: 0 mismatches on 150, 1,862 and 5,343 allocate calls.
- **Goal.**
  - `TcpTransport` and `SerialTransport`.
  - A mock board: a Python TCP server over `corelib`, the same C++ handler.
  - `RemoteAllocator` with timeouts, retry, circuit breaker and fallback. It always computes the local decision too, for parity.
  - An `elevsim parity` report.
- **Read.** ADR-0011/0012, DESIGN §3 and §6.2.
- **Create.** `src/elevsim/transport/{tcp,serial,mockboard}.py`, `src/elevsim/alloc.py` (`RemoteAllocator`), `src/elevsim/parity.py`, `schemas/protocol.schema.json` (final), `tests/integration/test_remote_*.py`.
- **Tests first.** Fault injection (TESTING §5: timeout, drop, invalid answer); a stale `seq` is dropped; `unknown_config` triggers a reconfigure; the parity report format.
- **DoD.** Card DoD; parity shows 0 mismatches across reference, local (ctypes), `elevcore_host`, loopback and mock.
- **Next.** C9.

### C9 — Firmware (PlatformIO) and Wokwi ✅ (PR #12; closed on mock and host parity)
- **Delivered.**
  - Firmware: `firmware/src/{main.cpp,net.cpp}` (WiFi TCP server on port 4242 with mDNS, serial loop always on), `firmware/include/{net.hpp,secrets.example.h}`.
  - `elevcore::LineReader`, shared with `elevcore_host` and tested in doctest and through the host.
  - A `wokwi` build env, `firmware/{wokwi.toml,diagram.json}`, `scripts/flash.{bat,sh}`, `docs/FLASHING.md`.
  - CI builds both images.
- **Wokwi:** the simulated ESP32 answered 126 of 150 calls with 0 mismatches (`results/parity/wokwi/`). The VS Code port forward then stopped connecting: it resets every connection after 5 s while the board idles with no crash (FLASHING §6). So C9 closes on mock and host parity, as its DoD allows. The real-board report belongs to the HW card.
- **Goal.** The firmware joins WiFi and runs a TCP server on port 4242 (mDNS `elevcore`), with the serial loop as fallback. Also: `secrets.example.h`, a flash script (`pio run -t upload`), a flashing guide, and a Wokwi project running the PlatformIO `firmware.bin`. Run the parity report against Wokwi.
- **Read.** ADR-0012, DESIGN §2 and §10.
- **Create.** `firmware/src/{main.cpp,net.cpp}`, `firmware/include/secrets.example.h`, `scripts/flash.{bat,sh}`, `firmware/{diagram.json,wokwi.toml}`, `docs/FLASHING.md`.
- **Tests first.** The NDJSON line framing and the error paths of the loop are shared with `elevcore_host` and tested there. The firmware build runs in CI.
- **DoD.** Card DoD; the Wokwi parity report is committed in `results/parity/`. If the Wokwi networking route fails, the reason is documented and the card closes on mock and host parity.
- **Next.** C10.

### C10 — Minimal replay GUI ✅ (PR #13)
- **Delivered.**
  - `gui/{index.html,lib.js,viewer.js,style.css}` loads files by picker, drag-and-drop, or `?run=<dir>&t=<s>`.
  - The shipped demo run is `gui/runs/lunch-office/`: 10 minutes of lunch traffic on `office_21f_6c`, with `marginal_cost`.
  - `gui/tests/lib.test.js` has 9 Node tests, including the motion tables to the millisecond and a replay of the demo trace. They run in a CI `gui` job.
  - The README has a screenshot.
- **Hosting:** GitHub Pages, published from `main` by `.github/workflows/pages.yml` (Gilad's choice, 2026-12-15).
- **Goal.** A minimal viewer (`gui/index.html`, classic scripts). It loads `output.csv` and `trace.jsonl` through a file picker or drag-and-drop and shows shafts, cars, doors and load, with play, pause, speed and a time slider.
- **Read.** ADR-0014, the trace schema.
- **Create.** `gui/{index.html,lib.js,viewer.js,style.css}`, `gui/tests/lib.test.js`.
- **Tests first.** `node --test`: CSV parsing; trapezoid interpolation matches the table times at both endpoints.
- **DoD.** Card DoD; a screenshot in the README; Node tests in CI.
- **Next.** C10b.

### C10b — Viewer redesign ("Glass Shaft") ✅ (PRs #15, #16)
- **Goal.** Make the viewer a product page: one building scene as the centre, a glass card system, four large metrics, and a plain-language explanation next to every number.
- **Delivered.**
  - **Language:** Hebrew (RTL) by default, with an English toggle (`gui/i18n.js`).
  - **Building scene:** floors, lit offices, glass shafts and capsule cars with doors, occupancy and light trails. Waiting people are coloured by how long they have waited, with call lamps.
  - **Explanations:** clicking a passenger or a car explains the decision in one sentence, with bars and collapsed technical details. This moves the "select a passenger" part of C12 forward.
  - **Method picker:** the same lunch hour replayed with every method (`gui/runs/lunch-office/methods/`), plus a comparison with the theoretical limit.
  - **ESP32 tab:** parity results.
  - **Bottom strip:** a timeline of calls per minute, waiting people and faults.
  - **First visit:** a three-step tour.
  - **Data:** `compare.json` and `evidence.json` are copied from our own result files (ADR-0014). C11's `elevsim report` regenerates them.
  - **Scene v2:**
    - People walk to the assigned car's landing, queue there, board and alight.
    - Cabins have doors, a lit interior, LED displays and a machine room.
    - The page fits one screen from 1280×665 and opens mid-run, playing at 1x.
- **Tests first.** `node --test`: passenger metrics equal `summary.json` to the millisecond for every shipped run; decision explanations, timeline series and outage spans. Scene v2 added drop-offs and queue order (16 tests).
- **Rounds.**
  - PR #15 delivered the product layout.
  - PR #16 (scene v2) delivered walking passengers, real cabins and the one-screen layout. It also fixed a negative count-up and dropped `backdrop-filter` from the large cards for speed.
- **Scenario picker (PR #18).**
  - Eight real-engine scenarios from `gui/scenarios.json`, regenerated by `scripts/gui_runs.py`.
  - The page opens on the 12-floor, 3-car office; the tower is kept as "Busy tower".
  - A one-car twin shows the waiting jump.
  - Also: an `output.csv` download, and the page fits windows down to about 609 px tall.
- **Viewer extras (PR #19):**
  - per-car status chips, with the next stops from the trace's planned queue;
  - waiting labels ("↑12·E2");
  - p95 and stops in the metrics and the comparison;
  - 60x speed and step-to-next-event;
  - a share link (`car=` added).
  - QR code for the link: dropped (Gilad, 2026-12-16).
- **Method names (PR #21):** First arrival (LOOK), Round robin and Nearest car, each with a one-line rule. Ours stays "Smart (ours)". On short screens the Methods tab fits without scrolling (the limit note moves to hover).
- **Open.** Gilad may add his own design changes as a follow-up PR.
- **Next.** C11 ✅. The design rounds are closed (PRs #15, #16, #18, #19, #21).

### C11 — Results pipeline, scripts, README, release ✅
- **Goal.** `elevsim report` regenerates the viewer's `compare.json` and `evidence.json`, the tables, charts, README generated sections and deliverables map. The one-click scripts build the C++ core as part of setup. Final README. Tag **`v0.1.0`**.
- **Read.** README outline, ADR-0016.
- **Create.** `src/elevsim/report/*.py`, `scripts/{setup,demo,test}.{bat,sh}`, `results/` summaries, the README.
- **Tests first.** Generated sections replace only the text between markers; the deliverables map lists existing files only; the report is deterministic.
- **DoD.** Card DoD; `scripts/setup` and `scripts/demo` work on a clean Windows checkout (with the documented compiler prerequisite); release notes; tag.
- **Done.**
  - `elevsim report [--check] [--scenarios]` (`src/elevsim/report/`) writes the README deliverables map and the results, hardware and conclusion sections, `docs/img/results-phase1.svg` and `gui/evidence.json`. `--scenarios` rebuilds the viewer runs in-process (byte-identical to the old `scripts/gui_runs.py`).
  - Tests (`tests/unit/test_report.py`): marker-only replacement, existing files only, deterministic, committed files equal a fresh render, results carry the current core hash.
  - `phase1`, `outage` and the parity reports were rerun on the current core (after C9). Every experiment cell is identical; parity has 0 mismatches.
  - `scripts/{setup,demo,test}.{bat,sh}`; `python -m elevsim`; README with a live link and screenshot at the top; `CHANGELOG.md`; version 0.1.0.
  - PR #23. The tag `v0.1.0` goes on right before Gilad submits, on the version he submits (his call, 2026-12-16).
  - `scripts/screenshots.py`: the viewer at both review sizes in Hebrew and English, in one command.
- **Next.** HW (when the board is present), otherwise C12.

### HW — Real board (does not block any other card)
- **Goal.** Flash with `pio run -t upload`. Run parity over USB and over WiFi through a phone hotspot. Measure the round trip and `compute_us` (median, max). Rehearse the demo with a mid-run unplug to show the fallback.
- **Create.** `results/parity/board_{usb,wifi}.md` and the README numbers, both via the report.
- **DoD.** 0 mismatches; numbers generated; a patch tag.

## Phase 2

### C12 — Full GUI and `explain` ✅ (PRs #25, #27)
- **Goal.** A per-car timeline. Selecting a passenger shows their decision trace. `elevsim explain <run> <request_id>` prints the same table.
- **Done.**
  - A Timeline tab with a floor-over-time chart: one line per car, door stops and outages, the selected car or passenger highlighted, click to seek.
  - The passenger's journey (call, boarding, bounce and retry, arrival) under the explanation.
  - `elevsim explain RUN ID`: the same journey and cost table, plus the predicted against the actual dropoff.
  - Tests: Python and Node pinned to the same facts (ADR-0014, C12 revision).
- **Next.** C13 (order from 2026-12-17: C13, C14, the live in-browser simulation, then C15–C16).

### C13 — Evaluation across profiles and loads ✅
- **Goal.** The full paired grid (4 profiles × 4 loads × R seeds) plus failure cells. Win-count and ablation tables, tail metrics, and the trade-off discussion in the README conclusion. Recheck the references.
- **Done.**
  - `eval`: R = 10 (160 cells, 960 runs). `eval_outage`: one car out for 10 minutes, four profiles × 100% and 150% load × 10 seeds (80 cells). 0 checker violations.
  - `elevsim report` writes the main story (the wins matrix per profile and load, against each method, tail and cost, ablations by load, outage) and the conclusion from them. `src/elevsim/report/evaluation.py` is scored with the ADR-0016 rules.
  - `phase1` stays as the v0.1.0 snapshot behind the viewer's win counts, so the viewer does not change.
  - References (ALGORITHM §7) checked against Crossref and publisher listings. Page ranges and DOIs were added, and it notes that CIBSE Guide D 2020 has a 2025 successor.
- **Next.** C14.

### C14 — Mutation testing ✅
- **Done.**
  - The C++ core is mutated by a source-level runner, `tests/mutation/core.py`, instead of Mull. Mull's runner sees only the doctest binary, while the core's strongest tests drive it from Python through the C ABI (TESTING §6, ADR-0015).
  - mutmut mutates the Python simulator and checker, on Linux (WSL locally).
  - Both scores and the surviving mutants are written into TESTING §6 by `elevsim report`. `mutation.yml` reruns both by hand and weekly.
- **What the survivors showed, and the tests added.**
  - Doctests for malformed configure and allocate fields, a lone `{`, CR before the size limit, `explain`, `seq` 0 in error replies, `handle()`, `eligible()`, and `look_eta` ignoring the capacity filter.
  - Golden runs (`tests/golden/runs/`) that pin the trace and the run counters, including an outage with evacuations under a non-zero boarding spread (no golden had one) and a full-car crowd that bounces.
  - Parity vectors for all five strategies and a crowd set with full cars and a car out of service.
  - Exact checker messages, and tests for evacuation exits in the capacity rule, exact travel bounds, guarded-run edges and broken retry chains.
  - Engine tests for the guards' boundaries, exact snapshots per mode, the open-door estimate, an outage during an open-door dwell or ending during an evacuation, and two outages.
  - Dead or redundant code removed (`Passenger.order`, the checker's sort key, a redundant event-name test). Equivalent mutants are listed with reasons.
- **Tag `v0.2.0` only on Gilad's word.**
- **Next.** The live in-browser simulation.

### Live in-browser simulation (decided 2026-12-15; placed after C14 on 2026-12-17) ✅
- **Goal.** Run the simulation live in the viewer, so a visitor can add a passenger or break an elevator mid-run.
  - Adding a passenger is a new call event; breaking an elevator is an outage start with evacuation.
  - An interactive session exports its requests and outages, so `elevsim simulate` reproduces it on the PC.
- **Approach.**
  - Compile the C++ core to WebAssembly with Emscripten (not installed yet).
  - Port the engine loop (`sim/engine.py`, about 520 lines) plus the boarding random stream (MT19937 + Python `gauss`) to JavaScript.
  - An ADR covers the duplicated engine loop.
- **Parity.** The WASM core must pass the golden vectors in Node CI. The JS engine must write byte-identical `output.csv` to Python on hand_4x2, the contract example, and overload and outage runs.
- **Estimate.** About 2.5–3 sessions: core about 0.5–1, engine and parity about 1.5 (the risk is float and `gauss` parity), controls about 0.5.
- **Done (2026-12-17, after C15–C16 on Gilad's order).** [ADR-0018](adr/0018-live-browser-simulation.md).
  - The core builds unchanged to a 57 KB WebAssembly module in the pinned emsdk image, through Docker locally and in CI and Pages.
  - `gui/engine.js`, `gen.js` and `rng.js` transcribe the engine, the generator and CPython's random streams.
  - **Parity.** Byte-identical `output.csv` and `trace.jsonl` on all 29 recorded runs and every golden. The random streams match at the millisecond: 1,000,000 boarding times and about 957,000 requests. The floats differ in the last bit, as they also do between Windows and Linux CPython.
  - **Live tab.** It opens first: building, profile, rate, seed, click to add a passenger or break a car, and a side-by-side comparison with a baseline.
  - **Sessions.** Edits roll back to a checkpoint, so a session equals one run of its final inputs. `elevsim replay` checks an exported session on the PC.
- **Next.** C17, or HW, on Gilad's word.

## Phase 3

### C15 — Capacity engine ✅
- **Done.** [ADR-0017](adr/0017-capacity-divergence-criterion.md) sets the criterion: the number of people in the system must not grow over the second half of the arrival window (slope ≤ 5% of the arrival rate, majority of five seeds). `elevsim capacity` brackets each profile's limit in steps of ×1.5 and bisects to ±2%.
- **First result** (`results/capacity/office/capacity.json`, 16 searches in 9.4 minutes): `marginal_cost` sustains 22–43% more traffic than the best baseline in every profile. ADR-0017 has the table.
- **Next.** C16.

### C16 — What-if analysis and `CAPACITY.md` ✅
- **Goal.** What-if variants as schema-valid contract JSON files: +1 car, an express car, speed +25%, capacity +25%. Capacity curves and the what-if table are generated into `CAPACITY.md`. The README main story section.
- **Done.**
  - Five variants of the 21-floor, 6-car office in `configs/buildings/whatif_*.json`: +1 car, +1 express car (lobby and floors 11–20), speed +25%, capacity +25%, and one car out of service. `elevsim whatif --spec configs/capacity/whatif_office.json` repeats the C15 search for `marginal_cost` on each (20 searches in 6.4 minutes with 16 jobs).
  - `elevsim report` generates CAPACITY.md §3–5 (the curves chart, the limits per method, the what-if table, findings chosen by the numbers) and a capacity part of the README main story.
  - **Result.** A seventh car raises the limit by 15–22%, an express one by 18–29% (most in up-peak); capacity +25% by 9–17%; speed +25% by 0–3%, within the resolution. One car out of service lowers it by 18–22%, and five cars with `marginal_cost` still sustain at least as much as the best baseline with six.
- **Tag `v0.3.0` only on Gilad's word.**
- **Next.** C17, the live in-browser simulation or HW, on Gilad's word.

### C17 — Optional
- GUI comparison mode (two runs, a shared clock, running totals) published on GitHub Pages.
- An idle-car parking variant.
- `elevsim export-class`: the C++ core with its C ABI and a Python wrapper, for the class repository.
