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
  - Phase 1: shafts, cars, doors, load, play/pause/speed/slider.
  - Phase 2: a per-car timeline, and selecting a passenger shows their decision trace.
  - Optional: comparing two runs side by side.

## Consequences
- The viewer opens with a double-click and can be hosted on Pages unchanged.
- The GUI is excluded from Python coverage; Node unit tests cover its logic.
