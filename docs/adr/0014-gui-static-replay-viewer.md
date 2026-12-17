# ADR-0014: GUI as a static HTML/canvas replay viewer

- Status: Accepted
- Date: 2026-12-15

## Context
- An allocation GUI is required [SPEC], and its design is free.
- The simulation must never wait on rendering [DECISION].
- The viewer should open anywhere and can later be published on GitHub Pages.

## Options
1. **Static HTML + JS canvas** that loads exported run files.
2. **Live pygame view.** Coupled to the simulation loop, needs a Python install to view, and cannot go on Pages.
3. **JS framework with a build step.** A heavier toolchain for no gain here.

## Decision
Option 1.
- **Structure:**
  - A single `gui/index.html` with classic `<script>` files. ES modules are blocked on `file://` in Chrome.
  - No dependencies and no build step.
- **Loading:**
  - File picker or drag-and-drop for `output.csv`, plus `trace.jsonl` when present.
  - On Pages, `?run=<path>` fetches the files.
- **Motion:** car positions are interpolated from the trace's depart/arrive records with the same trapezoid formula. This is float math for display only; it never feeds back into results.
- **Tests:** pure functions (CSV parsing, interpolation) live in `gui/lib.js` behind a small UMD wrapper. CI runs `node --test` on them.
- **Phases:**
  - Phase 1: shafts, cars, doors, load, play/pause/speed/slider. Since C10b this also covers selecting a passenger to see their decision.
  - Phase 2: a per-car timeline.
  - Optional: comparing two runs side by side.

## Revision 2026-12-16: product viewer (C10b)
- **Layout:** one building scene takes 7/12 of the width, and a side panel has three tabs: why this elevator, method comparison, ESP32. Four metrics sit above and a timeline below.
  - Every number carries a one-line plain-language definition. Statistical terms stay inside "Technical details".
- **Language:** Hebrew (RTL) by default, with an English toggle. Interface text lives in `gui/i18n.js`, so `viewer.js` holds no strings.
- **Demo data:**
  - The same `requests.csv` is replayed with every method, each written by `elevsim simulate --config configs/buildings/office_21f_6c.json --requests gui/runs/lunch-office/requests.csv --strategy S --name S`.
  - `compare.json` copies the metrics from those runs' `summary.json`.
  - `gui/evidence.json` copies the win counts from `results/experiments/phase1/comparison.json` and the parity totals from `results/parity/`. Every entry names its source file. Since C11, `elevsim report` writes it, and a test fails when the committed file differs from a fresh render.
  - A Node test recomputes each run's mean times from its `output.csv` and requires them to equal `compare.json`, so the page cannot drift from the runs.
- **Dependency:** web fonts (Rubik, JetBrains Mono) load from Google Fonts. Without a network the page falls back to system fonts. There is still no build step and no script dependency.
- **Motion:** car positions are still display-only interpolation. Animations respect `prefers-reduced-motion`.
- **Scene v2 (2026-12-16):**
  - **People:** they are drawn as pictograms. A caller walks from the floor's entrance to the landing of the car assigned to them, so the allocation is visible as a place in a queue. They then walk into the cabin when the doors open, and walk out at their floor.
  - **Elevators:** cabins have sliding door leaves, a lit interior while the doors are open, an occupancy bar, LED floor displays and a machine room. Door timing comes from the trace (`door_open_ms`, `door_close_ms`). Walking lengths are display-only wall-clock animations.
  - **Fit:** the page fits one screen from 1280×665 upward.
  - **Rendering cost:** large cards carry no `backdrop-filter`, because the per-frame canvas redraw would force a re-blur under it.
- **Scenarios (2026-12-16):**
  - **Manifest and script:** `gui/scenarios.json` lists the demo runs. `elevsim report --scenarios` (formerly `scripts/gui_runs.py`, now a wrapper) regenerates each one with `elevsim generate` and `elevsim simulate` for every strategy, and writes `compare.json` from the runs' `summary.json`. Rerunning it reproduces the committed files byte for byte.
  - **Opening scenario:** a 12-floor, 3-car office (`configs/buildings/office_12f_3c.json`). With six shafts the people and doors are hard to read on a laptop screen; three cars still leave a real choice to explain.
  - **One-car twin:** `office_12f_1c.json` shares the seed, floors and occupants with the 3-car building, so it gets the same requests. With one car there is no allocation, so its run uses only the proposed strategy, and the page compares it with the 3-car twin instead of other methods.
  - **Status and metrics:**
    - A car's next stops and load come from the `state.queue` and `state.load_kg` of its last trace record, so the page shows the plan the core produced, not a guess.
    - Stops count the `doors_opened` records, which is the engine's own definition. p95 is nearest-rank, as in `elevsim.metrics`.
    - `compare.json` carries each run's `stops`, and a Node test ties both to the files.
  - **Guard:** a Node test checks every scenario. Its requests hash matches each trace, its car count matches, and each run's mean times equal `compare.json`.
- **Revision (C12, 2026-12-16): journey, per-car timeline, `elevsim explain`.**
  - **Journey:** `lib.journey` follows a passenger across bounces and retries, from `output.csv` and the trace's `bounce` records. The "why" pane lists the steps; each seeks to its time.
  - **Timeline tab:** a space-time chart (floor over time), a 3-minute window around the playhead, with the future dimmed. Cars are neutral lines with direct labels at the playhead, so no per-car colour is needed. Only the selected car turns accent; a selected passenger adds their wait (dashed) and ride. Tracks are sampled every 500 ms once per run (`lib.carTrack`).
  - **CLI:** `elevsim explain` (`src/elevsim/explain.py`) prints the same journey and the same cost table. Python and Node tests pin both to the same facts (R17 in `outage`, R41 in `office-lunch`).
  - **Review fixes (2026-12-16):**
    - A journey step keeps that passenger selected.
    - An out-of-service car shows no next stops; the trace keeps its last plan, so `carStatusAt` reports `out` and drops the queue. The "why" header says it is out of service.
    - Timeline cars get their own hue when there are at most three (blue, magenta, yellow): validated for colour-blind readers on the panel surface. More cars stay neutral with direct labels. The passenger's wait and ride are white; doors open thicken the car's own line; an outage is a faint red band.
    - The side panel has a fixed width (`clamp(420px, 36vw, 540px)`), so it no longer changes with the tab or text. The building header puts the floors and cars line under the title.
    - Axis labels stay inside the chart. The chart legend fades under the time bubble. An inline favicon removes the only console error (a 404).

- **Revision (2026-12-17): the Live tab ([ADR-0018](0018-live-browser-simulation.md)).**
  - **Live first.** The page opens on a simulation running in the page. It draws a live run with the same code as a recorded one. The recorded tabs and their numbers are unchanged.
  - **Still no build step for the page itself.** The only generated asset is `elevcore.wasm`, which CI and the Pages workflow build from `core/`. `gui/live.json` (the buildings and profiles the Live tab offers) is written by `elevsim report`, like `evidence.json`.
  - **Double-click.** Opening `index.html` as a local file still replays recorded runs. The live simulation needs a web server (`scripts/demo`) to load the module.

## Consequences
- The viewer opens with a double-click and can be hosted on Pages unchanged.
- The GUI is excluded from Python coverage; Node unit tests cover its logic.
