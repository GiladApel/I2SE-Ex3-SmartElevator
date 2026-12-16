# Changelog

## v0.1.0: Phase 1 (2026-12)

The first complete version: simulator, allocation core on the PC and the ESP32, checker, experiments, replay viewer and generated results.

### What is in it
- **Class contract I/O.** `SimulationConfig` and `requests.csv` in, `output.csv` out, exactly as the contract defines them (C1).
- **One C++ allocation core** (`core/`), built from the same source as a PC library (C ABI, ctypes) and as ESP32 firmware (PlatformIO) (C2, ADR-0003).
- **Directional-sweep routing and time prediction** in the core; the simulator executes the same route plan the allocator predicts with (C3, C4).
- **Marginal-cost allocation** with a bounded capacity filter, plus the baselines `look_eta`, `nearest_car` and `round_robin` and two ablations (C5, PR #10).
- **Event-driven simulator** on an integer-millisecond clock: the same `output.csv` bytes on Windows and Linux (C4, ADR-0009).
- **Invariant checker** at the end of every run; outages with evacuation; overload and retry chains (C6).
- **Paired experiments** (`elevsim compare`): traffic profiles × loads × seeds, win counts and sign tests (C7, ADR-0016).
- **Remote path to the board:** TCP and serial transports, a mock board, fallback to the local core, and parity reports (`elevsim parity`) (C8). Firmware with a WiFi TCP server and a Wokwi project (C9).
- **Replay viewer** on GitHub Pages: a building scene, an explanation for every choice of elevator, eight scenarios, every method, and board parity. Hebrew by default, with English (C10, C10b, PRs #13–#21).
- **Results pipeline:** `elevsim report` writes the README results, hardware and conclusion sections, the deliverables map, the results chart and the viewer's `evidence.json` from the result files. A test fails when any of them is stale (C11).
- **One-click scripts:** `scripts/setup`, `scripts/demo`, `scripts/test` and `scripts/flash`, for Windows and Linux (C11).

### Results
See the generated [Results](README.md#results) and [Conclusion](README.md#conclusion) sections. In short, on 80 paired cells (21 floors, 6 cars), `marginal_cost` had the lower mean total time in at least 79 of 80 cells against every baseline. Board parity across the in-process, native-host and mock-board cores shows 0 mismatches.

### Known limits
- The real ESP32 has not been measured yet (card HW). Wokwi answered 126 of 150 calls with 0 mismatches before its port forward stopped connecting (docs/FLASHING.md §6).
- The experiment covers one building. Card C13 widens the grid.
