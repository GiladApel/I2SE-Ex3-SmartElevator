# I2SE Ex3 — Smart Elevator Allocation

Destination-dispatch elevator allocation. An event-driven PC simulator runs a marginal-cost allocator, and an ESP32 runs the same allocation core over WiFi.

> **Status:** planning complete. Implementation follows [`docs/ROADMAP.md`](docs/ROADMAP.md). Sections marked *generated* are rebuilt by `elevsim report`; do not edit them by hand.

## Deliverables map
<!-- BEGIN GENERATED:deliverables -->
| # | Assignment item | Files | Command |
|---|---|---|---|
| 1 | Repository | this repo, `.github/workflows/` (C1) | `git clone …` |
| 2 | Optimization problem | [docs/SRS.md §2](docs/SRS.md#2-the-optimization-problem) | — |
| 3 | High-level design | [docs/DESIGN.md §1–3](docs/DESIGN.md) | — |
| 4 | Low-level design | [docs/DESIGN.md §5](docs/DESIGN.md#5-low-level-design), `src/` | — |
| 5 | Allocation method | [docs/ALGORITHM.md](docs/ALGORITHM.md), `core/` (C++, C2, C3, C5) | `elevsim explain RUN R2` (C12) |
| 6 | Simulation JSON (class contract) | [docs/CONTRACT.md](docs/CONTRACT.md), [schema](schemas/elevator-contract.schema.json), `configs/buildings/` (C1) | `elevsim validate CONFIG` (C1) |
| 7 | Request list + generator | `src/elevsim/gen.py`, `configs/traffic/`, `data/requests/` (C1, C7) | `elevsim generate …` (C1) |
| 8 | Simulation + GUI | `src/elevsim/sim/` (C1, C4), `gui/` (C10, replay viewer) | `scripts/demo` (C11) |
| 9 | Testing strategy | [docs/TESTING.md](docs/TESTING.md), `tests/` | `scripts/test` (C11) |
| 10 | Simulator output | `results/runs/*/output.csv` (C1) | `elevsim simulate …` / `elevsim check …` (C1, C6) |
| 11 | ESP32 + WiFi | `core/`, `firmware/` (PlatformIO), `src/elevsim/transport/` (C2, C8, C9) | `elevsim parity …` (C8) |
| 12 | Conclusion | [Results](#results) (C11, C13) | `elevsim report` (C11) |
<!-- END GENERATED:deliverables -->

## Quickstart
One-click scripts arrive in card C11.

| Windows | Linux / macOS | What it does |
|---|---|---|
| `scripts\setup.bat` | `scripts/setup.sh` | venv + install + pre-commit |
| `scripts\demo.bat` | `scripts/demo.sh` | generate → simulate (proposed + baseline) → check → report → open the GUI |
| `scripts\test.bat` | `scripts/test.sh` | ruff, mypy, pytest (the same gates as CI) |
| `scripts\flash.bat COMx` | `scripts/flash.sh PORT` | build and flash the PlatformIO firmware (same C++ core) to the ESP32 |

## Replay viewer
![Replay of a 10-minute lunch period: 21 floors, 6 cars, one passenger's decision explained](docs/img/gui-replay.png)

`gui/index.html` replays a run from its `output.csv` and `trace.jsonl`. The page is in Hebrew by default, with an English toggle.
- **The building:** cars, doors, occupancy, and waiting people coloured by how long they have waited.
- **Explanations:** click a passenger or a car to see, in one sentence, why that elevator was chosen. Bars and the full cost table are one click further.
- **Scenarios:** eight precomputed runs (`gui/scenarios.json`), each replayed under every method:
  - a 12-floor, 3-elevator office at lunch, which is where the page opens;
  - the morning rush, the end of day, meetings between floors, and an elevator out of service;
  - the 21-floor tower, a small 4-floor building, and a single elevator.
- **Data:** `python scripts/gui_runs.py` regenerates every run with the real engine.
- **While it plays:**
  - every elevator has a status chip: floor, direction, people, next planned stops, and load and stops on hover;
  - waiting people carry a "↑12·E2" label where there is room;
  - p95 and stop counts appear in the metrics and the comparison.
- **Controls:** playback at 1x, 5x, 20x and 60x, plus a step to the next event. "Share" copies a link to the exact view.
- **Comparison:** the methods are compared with each other and with the theoretical limit. An ESP32 tab shows the board parity, and `output.csv` can be downloaded.
- **Live demo:** [giladapel.github.io/I2SE-Ex3-SmartElevator](https://giladapel.github.io/I2SE-Ex3-SmartElevator/?run=runs/lunch-office&t=300), published from `main` by `.github/workflows/pages.yml`.
- **Open it locally:** double-click `gui/index.html`, then drop in the two files from `results/runs/<name>/`.
- **Link options:**
  - `?run=runs/<scenario>&t=<seconds>` loads a scenario;
  - `&m=<strategy>` picks the method;
  - `&req=<id>` selects a passenger, `&car=<id>` an elevator;
  - `&tab=compare|board` opens a tab;
  - `&lang=en` switches to English.
- **No build step** (ADR-0014). Car motion is display-only interpolation of the trace.

## How it works
- **Contract-exact I/O.** We read the class `SimulationConfig` and `requests.csv` and write `output.csv` exactly as the class contract defines them. Our own data (run config, trace, summary, board protocol) lives in separate files.
- **Event-driven simulator.** Integer-millisecond clock, trapezoid motion tables. Exact event times, the same bytes on every machine, and thousands of runs in seconds.
- **One stop-ordering rule.** Every car follows the same directional sweep, so its future is predictable.
- **Marginal-cost allocation.** Each car is asked how much later everybody would arrive if it took the new passenger. The car that adds least wins, provided it never overflows its capacity. See the [worked example](docs/ALGORITHM.md#6-hand-solved-scenario-golden-test-testsgoldenhand_4x2).
- **One C++ core, two targets.** The allocation core is written once in C++. Python calls it through a C ABI on the PC, and PlatformIO builds the same source into the ESP32 firmware. The simulator sends every request over WiFi; if the board is slow or gone, the local core answers and the fallback is logged.
- **Self-checking runs.** Every run ends with an invariant checker. A parity report proves the board picks the same car as the PC for every request.

## Main story: the simulator as an experiment engine
<!-- BEGIN GENERATED:main-story -->
_Generated from results in cards C13 and C16: paired win counts against baselines, the ablation, and the capacity and what-if analysis ([docs/CAPACITY.md](docs/CAPACITY.md))._
<!-- END GENERATED:main-story -->

## Results
<!-- BEGIN GENERATED:results -->
_No results yet. Generated by `elevsim report` from `results/` (card C11)._
<!-- END GENERATED:results -->

## Hardware link
<!-- BEGIN GENERATED:hardware -->
_Parity and round-trip timing for Python reference, native host, mock board, Wokwi and the real board (cards C8, C9, HW)._
<!-- END GENERATED:hardware -->

## Documentation
[Plan](docs/PLAN.md) · [Requirements](docs/SRS.md) · [Design](docs/DESIGN.md) · [Algorithm](docs/ALGORITHM.md) · [Testing](docs/TESTING.md) · [ADRs](docs/adr/README.md) · [Roadmap](docs/ROADMAP.md) · [Capacity](docs/CAPACITY.md) · [Class contract](docs/CONTRACT.md)

## Conclusion
<!-- BEGIN GENERATED:conclusion -->
_Written after the evaluation (card C13), from generated results._
<!-- END GENERATED:conclusion -->
