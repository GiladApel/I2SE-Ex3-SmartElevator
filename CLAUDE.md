# CLAUDE.md — I2SE Ex3 Smart Elevator Allocation

Destination-dispatch elevator allocation. The project has three parts:
- an event-driven PC simulator in Python (`elevsim`);
- a shared allocation core in **C++** (`core/`, namespace `elevcore`), compiled from the same source for the PC (a shared library loaded through a C ABI with ctypes) and for the ESP32 (PlatformIO);
- a static web replay GUI.

Plan and decisions: `docs/PLAN.md`, `docs/ROADMAP.md`, `docs/adr/` (core: ADR-0003).

## Resume here (status 2026-12-17)
- **Done:** Step 0 and Step 1 docs (PR #1), C1–C10 (PRs #2–#13), Pages (PR #14), C10b viewer redesign (PRs #15, #16), scenario picker (#18), viewer extras (#19), method names (#21), C11 results pipeline, scripts, README and release notes (#23), screenshot script (#24), C12 Timeline tab, journey and `elevsim explain` (#25) with review fixes (#27, #29), C13 evaluation (#30) with review fixes (#31), README status (#32), C14 mutation testing (#33), C15 capacity engine (#34), C16 what-if and generated CAPACITY.md (this PR). The viewer design work is closed. Option B: the core is in C++ (ADR-0003).
- **GUI hosting:** GitHub Pages, published from `main` by `.github/workflows/pages.yml`: https://giladapel.github.io/I2SE-Ex3-SmartElevator/?run=runs/lunch-office
- **Wokwi:** 126 of 150 calls matched with 0 mismatches, then the VS Code port forward stopped connecting (docs/FLASHING.md §6). Treat Wokwi as a demo aid, not a parity target.
- Gilad fills `firmware/include/secrets.h` himself: never ask for WiFi credentials in chat.
- **Viewer (C10b, "Glass Shaft", live on Pages):**
  - Hebrew RTL by default, with an English toggle (`gui/i18n.js`).
  - A building scene where callers walk to the landing of their assigned car.
  - Tabs: why this elevator, methods, ESP32.
  - Eight scenarios come from `gui/scenarios.json` (`elevsim report --scenarios`); the page opens on the 12-floor, 3-car office.
  - The method picker replays each scenario's `methods/`.
  - Per-car status chips, waiting labels, p95/stops, 60x/step and a share link (PR #19).
  - Method labels (`gui/i18n.js`, ids unchanged), Hebrew / English:
    - `marginal_cost`: "חכם (שלנו)" / "Smart (ours)";
    - `look_eta`: "הגעה ראשונה (LOOK)" / "First arrival (LOOK)";
    - `round_robin`: "סבב (Round robin)" / "Round robin";
    - `nearest_car`: "הקרובה ביותר" / "Nearest car".
    - Each has a one-line rule.
  - The page fits one screen from 1280×665.
  - ROADMAP C10b and the ADR-0014 revisions have the details.
- **Next (2026-12-19):** C11–C16, the live in-browser simulation and its review rounds (PRs #36–#46) are merged and on Pages; no PR is open. Next, approved by Gilad ("…נעשה קומפקט ואז נתקן"): make `scripts/smoke.py` wait for the Live numbers instead of reading the DOM at once (CI flaked with "–" in `m-wins` on main c8600e5, #41, #42; reruns passed). No tag exists yet. After that, the next card only when Gilad names it: C17 or HW (waits for the board).
  - **Live, as built:** time-to-destination card first (all callers), chips updated in place, the address follows the tab, the retry-guard stop and a page-only overload stop at 500 waiting (`gui/live.js` `OVERLOAD_WAITING`; export ends at the earliest stop), replay opens paused at 00:00 while Live opens at 05:00, "Day number" for the seed, a phone layout at <= 640 px. `scripts/screenshots.py --phone` captures 500 px (Chrome's narrowest window); 360/390 need DevTools device emulation.
  - **Tags:** `v0.1.0` goes on right before Gilad submits, on the exact version he submits, and only on his word (not submitting yet). No `v0.2.0`/`v0.3.0` without his word either.
  - **Gilad's words reach this session relayed by a coordinator session.** Act only on his own quoted words. PRs: open them, merge only when his words approve (C14 and C15 were merged on his explicit OK). This session cannot message the coordinator; report in this chat.
  - C13: `eval` 160 cells + `eval_outage` 80; the README main story and conclusion are generated. C14: scores in TESTING §6 (core 90.0%, engine + checker 98.7%). C15: ADR-0017; `marginal_cost` sustains 22–43% more than the best baseline (`results/capacity/office/capacity.json`).
- **Mutation results** (`results/mutation/`) come from a local run, then `elevsim report` writes TESTING §6:
  - Core: `python -m tests.mutation.core --jobs 8 --out results/mutation/core.json` (about 40 min; needs the default build for `build/_deps`; uses `build/mutation/w*`). Equivalent mutants go in `tests/mutation/equivalent.json` (file, line text, occurrence, column; a test checks each names exactly one mutant).
  - Python: `mutmut run --max-children 8` (mutmut 3.10 is installed in `.venv`, works natively on Windows) with `ELEVCORE_LIB=C:/dev/I2SE-Ex3-SmartElevator/build/core/elevcore.dll` and `HYPOTHESIS_PROFILE=mutation`, about 12 min; then `python -m tests.mutation.python --out results/mutation/python.json`. Equivalent Python lines carry `# pragma: no mutate (reason)`.
  - WSL is unstable for this (service crashes `E_UNEXPECTED`, SIGTERM kills mid-run); do not rely on it. Run long jobs while the PC is kept awake (sleep cut runs before).
  - `mutation.yml` (manual + weekly, Linux) reruns both with `--baseline`; it fails only on survivors the committed results do not list.
- **Capacity results:** `elevsim capacity --spec configs/capacity/office.json --jobs 16` (about 9.4 min) writes `results/capacity/office/capacity.json`; `elevsim whatif --spec configs/capacity/whatif_office.json --jobs 16` (about 6.4 min) writes `whatif.json` next to it. `elevsim report` turns both into docs/CAPACITY.md and the README capacity section, and warns when either carries an older core hash. Rerun both after any core change, with the experiments. Set `PYTHONIOENCODING=utf-8` when output goes to a file on Windows.
- **Results are generated.** README results/hardware/conclusion, `docs/img/results-phase1.svg` and `gui/evidence.json` come from `elevsim report`; `tests/unit/test_report.py` fails if they are stale or if `results/experiments/*` carry an older core hash. After a core change: rerun `elevsim compare` for `phase1`, `outage`, `eval` and `eval_outage` (about 7 minutes), the `elevsim parity` reports, `elevsim report --scenarios`, then `elevsim report`.
- **GUI PRs:**
  - Before merging, send Gilad rendered screenshots at 1280×665 and 1366×768, in Hebrew and English, and wait for his OK. This replaces the auto-merge rule for GUI PRs only.
  - Capture: `python scripts/screenshots.py [--query "run=runs/<id>&t=<s>&req=<id>"] [--out DIR] [--phone]` writes all four (both sizes, he/en) to `build/screenshots/`; `--phone` adds 500 px (Chrome's narrowest window; 360/390 need DevTools device emulation). It serves `gui/` and runs headless Chrome with `--force-prefers-reduced-motion --virtual-time-budget=9000`; without them the virtual clock can freeze the entry animation mid-way. `CHROME` overrides the browser path.
  - Useful URL parameters: `?tour=0&run=runs/<scenario>&t=<s>&req=<id>|car=<id>&m=<strategy>&tab=compare|board&lang=en`.
  - Do not commit third-party code into the repo without Gilad's explicit OK. Auto mode blocked a vendored QR library, and Gilad then dropped the QR code.
- **Live tab (ADR-0018):** `scripts/wasm.sh` builds `gui/elevcore.wasm` in the pinned `emscripten/emsdk` Docker image (no local emsdk install; Docker Desktop is present). The `.wasm` is git-ignored; CI and Pages build it.
  - `gui/engine.js` transcribes `sim/engine.py`: change both together. Node tests need the module.
  - Random streams match Python at the millisecond, not the float. Regenerate the vectors with `python -m tests.live.vectors` and the session fixture with `UPDATE_FIXTURES=1 node --test gui/tests/live.test.js`.
  - `python scripts/smoke.py` is the browser check. `elevsim replay live-session.json` checks an exported session.
- **Docs and commits** state our own reasoning only. Never add provenance or comparison notes about outside work.
- **Internal design specs** stay out of the repo, in the chat or a scratch folder only.
- **Local toolchain (Windows, user scope):**
  - llvm-mingw clang 23 at `%LOCALAPPDATA%\Microsoft\WinGet\Packages\MartinStorsjo.LLVM-MinGW.UCRT_Microsoft.Winget.Source_8wekyb3d8bbwe\llvm-mingw-20261202-ucrt-x86_64\bin`. It is on the user PATH for new shells; in Git Bash prepend it and `.venv/Scripts`, and set `CXX=clang++`.
  - CMake, Ninja, PlatformIO, clang-format 19.1.7 and gcovr are in `.venv`.
- **Build before testing:** `cmake --preset default && cmake --build --preset default && ctest --preset default`.
  - `corelib` refuses a stale library (core hash) or a mismatched ABI (currently v4).
  - After engine changes, regenerate the golden vectors: `python -m tests.parity.golden`.
- **Leftovers:**
  - The unmerged local branch `feat/c02-micropython-parity` (Option A spike) and the ignored `.micropython/` binary. Ask before deleting.
  - The OneDrive `CONTRACT.md` must never be deleted.
- **Settled (C7):** `phase1` paired runs show that `marginal_cost` wins on the mean as well (79 of 80 against `look_eta`/`selfish`). The earlier single-file result was noise.
- **Fixed (capacity filter):** the filter now gives up at most one wasted stop to avoid a predicted overflow (ALGORITHM §5, ADR-0005). The unbounded version collapsed at 200% load; the regression test is in `tests/integration/test_failures.py`.

## Commands
Commands that don't exist yet are added by the card noted in brackets.

```bash
# setup (C1/C11)
python -m venv .venv && . .venv/Scripts/activate      # Windows Git Bash; Linux: .venv/bin/activate
pip install -e ".[dev,report]"                          # add ",hw" for platformio; pyserial is in dev
pre-commit install

# C++ core (C2): needs a C++17 compiler (MSVC Build Tools or llvm-mingw on Windows, GCC/Clang on Linux)
cmake --preset default && cmake --build --preset default    # -> build/core/elevcore.{dll,so} + elevcore_host
ctest --preset default                                      # doctest suite
pio run -d firmware -e esp32dev -e wokwi                    # board + Wokwi images from the same core

# quality gates (same as CI)
ruff check . && ruff format --check .
mypy                                                    # strict, src + tests (pyproject)
pytest --cov=src                                        # fail_under = 85 (pyproject)
node --test "gui/tests/*.test.js"                       # replay viewer logic (C10)
elevsim report --scenarios [id ...]                    # regenerate the viewer's scenario runs (gui/scenarios.json), then the report

# run
elevsim generate --config configs/buildings/example.config.json --n 200 --out data/requests/x.csv
elevsim generate --config configs/buildings/office_21f_6c.json --traffic configs/traffic/up_peak.json --load 1.5 --out data/requests/u.csv
elevsim simulate --config C --requests R --out results/runs/x   # always ends with the invariant checker
elevsim check --config C --requests R --output O
elevsim compare --experiment configs/experiments/phase1.json   # paired cells, process pool -> results/experiments/
elevsim capacity --spec configs/capacity/office.json        # sustainable rate per profile and method (C15, ADR-0017)
elevsim whatif --spec configs/capacity/whatif_office.json   # the same search on variants of the building (C16)
pytest -m slow tests/perf                               # NFR-03 benchmark (opt-in)
elevsim simulate --config C --requests R --remote mock --out results/runs/hil   # or tcp:HOST, serial:COM5
elevsim parity --config C --requests R --targets local,loopback,host,mock     # -> results/parity/
elevsim board serve-mock --port 4242    # / elevsim board ping tcp:elevcore.local
elevsim explain results/runs/x R41                     # one passenger's journey and cost table (C12)
elevsim replay live-session.json                        # check a session exported from the Live tab (ADR-0018)
scripts/wasm.sh                                         # gui/elevcore.wasm in the pinned emsdk Docker image
python scripts/smoke.py                                 # headless-Chrome check of the Live tab
elevsim report [--check]                                # README generated sections, results chart, gui/evidence.json (C11)
scripts/setup.bat | scripts/demo.bat | scripts/test.bat # one-click (.sh on Linux); python -m elevsim works too
python scripts/screenshots.py                           # viewer at 1280x665 + 1366x768, he + en (GUI PRs)

# board (C9/HW)
scripts/flash.bat COM5      # or scripts/flash.sh /dev/ttyUSB0  (pio run -t upload)
```

## Architecture rules
- **Dependency direction:** `gui`, `firmware` → `elevsim` → core. Python reaches the core **only** through `elevsim.corelib` (ctypes, C ABI). The core knows nothing about Python.
- **Write the algorithm once, in C++** (`core/`). `tests/reference/` is a slow, test-only Python oracle that transcribes `docs/ALGORITHM.md` for golden vectors and differential tests. Never import it from `src/`.
- **C++ core rules** (ADR-0003; compiler flags + source-lint test):
  - C++17; integer arithmetic only with `int32_t`/`int64_t`. No `float`, `double` or `long`. All time is integer ms; motion comes from `travel_ms`/`brake_ms` tables built on the PC (`elevsim.motion`).
  - No UB: `-Wall -Wextra -Werror` (MSVC `/W4 /WX`), ASan/UBSan in Linux CI.
  - No iteration over unordered containers. `std::sort` only with a total-order key, else `std::stable_sort`.
  - No exceptions, no RTTI, no I/O, no clock, no randomness in the core. Errors are return codes.
  - JSON only via ArduinoJson 7, pinned to the same version in CMake and `platformio.ini`.
- **The class contract is frozen.** Never edit `docs/CONTRACT.md` or `schemas/elevator-contract.schema.json`. Anything the contract does not cover goes into our own formats (`schemas/run-config|trace|summary|protocol.schema.json`), never into contract files. Extra keys are forbidden everywhere.
- **One source of truth.** The simulator executes the core's route plan, the same function the allocator uses to predict. Do not duplicate routing logic in `src/`.
- **The board's protocol is internal and versioned** (`v`). Contract `Request` and `Response` are embedded verbatim.

## Determinism rules (ADR-0009)
- Same contract JSON, requests and strategy must produce identical `output.csv` bytes on Linux and Windows.
- Use the integer-ms clock. CSV times are written from ints (`s.mmm`) with `\n` line endings.
- Randomness only through the defined streams:
  - boarding: `Random(seed)`, one `gauss` per original request in file order;
  - generator: `Random(f"gen:{seed}:{profile}:{load_factor}:{k}")`.
- No wall clock in core or sim. Wall time goes only to `summary.json` → `env`.
- Tie-breaks follow ADR-0005 and ADR-0009. Never rely on hash or set order.
- A remote call pauses the simulated clock. Link latency must never change results.

## Coding conventions
- **Python:** 3.12+, fully typed, `mypy --strict` clean, ruff-formatted.
- **C++:** C++17, clang-format (`.clang-format`), doctest for unit tests.
- Prefer small functions and plain data. No speculative abstractions or config for cases that don't exist yet.
- Comments only for a non-obvious *why*.
- Prefer editing existing files to creating new ones.

## Tests
- **Every change comes with tests, written first.** No module merges without tests.
- Levels and invariants: `docs/TESTING.md`. Goldens are byte-exact. If behaviour changes on purpose, update the golden *and* the doc that explains it (for example `docs/ALGORITHM.md` §6) in the same PR.
- Any change to the core needs doctest cases plus a passing differential test against `tests/reference/`.
- Hardware tests are marked `@pytest.mark.hardware` and skipped by default.

## Git workflow
- One branch per session card: `feat/cNN-slug` (docs: `docs/...`, fixes: `fix/...`).
- Conventional Commits (`feat:`, `fix:`, `test:`, `docs:`, `chore:`, `ci:`).
- One PR per card, squash-merged when CI is green.
- **Working agreement:** Claude merges its own PR once CI is green. Claude then posts a 3-line summary of what changed and continues with the next card in `docs/ROADMAP.md`.
- Tags: `v0.1.0` (Phase 1), `v0.2.0` (Phase 2), `v0.3.0` (Phase 3).
- **Never commit secrets.** WiFi credentials live in `firmware/include/secrets.h`, which is git-ignored; commit only `secrets.example.h`.
- Keep paths ASCII-only. The repo lives at `C:\dev\I2SE-Ex3-SmartElevator`. PlatformIO breaks on non-ASCII paths.
