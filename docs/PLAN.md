# Project plan — Smart Elevator Allocation (Ex3)

Course: Intro to OOP/OOD, Ariel University. Team: solo [DECISION]. The planning session was held on 2026-12-15.

## 1. Overview
We build an end-to-end destination-dispatch elevator system:
- an **event-driven PC simulator** that reads and writes the class contract exactly;
- a **marginal-cost allocator**, compared against classic baselines;
- the **same allocation core on an ESP32**, which the simulator queries over WiFi;
- a **replay GUI**;
- a **testing and evaluation pipeline** that generates every number in the docs.

**Main story** (README and presentation):
1. The discrete-event simulator is an experiment engine: fast and exact enough for thousands of paired comparisons.
2. Phase 3 uses it for capacity and what-if analysis: how much traffic the building sustains, and how that changes with an extra car, an express car, or different speed and capacity.

**Architecture in five lines**:
1. **Layers.** A pure core, `elevcore` (stop order, time prediction, car choice, board message handler), has no I/O, clock, randomness or floats. PC adapters in `elevsim` wrap it. The GUI is a static web replay page.
2. **Simulator.** Discrete-event, on an integer-ms clock. Motion is precomputed into `travel_ms[d]` and `brake_ms[d]` tables.
3. **Allocation.** Every car orders its stops with one directional sweep. The allocator picks the car with the smallest marginal increase in total passenger time, with capacity as a hard filter.
4. **Board.** The core is written once in C++ and compiled from the same source for the PC (a shared library loaded by Python through a C ABI) and for the ESP32 (PlatformIO). The board is stateless and speaks a versioned NDJSON protocol over WiFi TCP, USB serial or loopback. Timeouts fall back to the local core, and each fallback is logged.
5. **Checks.** Every run ends with the invariant checker. A parity report proves that every target picks the same car for every request.

Full details: [SRS](SRS.md) · [Design](DESIGN.md) · [Algorithm](ALGORITHM.md) · [Testing](TESTING.md) · [ADRs](adr/README.md) · [Roadmap](ROADMAP.md) · [Capacity (Phase 3)](CAPACITY.md) · [Contract](CONTRACT.md).

## 2. Assumptions
Each assumption has an ADR or a lecturer question; see §6.
- A1. Floor distance is the difference of floor numbers, including skipped numbers.
- A2. Time resolution is 1 ms; CSV times are written with 3 decimals.
- A3. One normal draw per passenger serves both boarding and leaving, and is mapped onto each car's distribution (ADR-0009).
- A4. Capacity = min(persons, ⌊kg / 75⌋) (ADR-0007).
- A5. A retry is a new request `<id>-retry<k>` at the bounce moment, and its time is measured from the first call (ADR-0008).
- A6. A failed car has a hard outage: riders are evacuated and everyone calls again (ADR-0010).
- A7. All cars follow the same directional sweep; strategies choose cars only (ADR-0004).
- A8. The board is stateless and receives a full snapshot per request (ADR-0011).
- A9. Traffic profile shares and rates follow Barney & Al-Sharif (2016), Siikonen (1997) and CIBSE Guide D. The exact defaults are ours.
- A10. Performance targets (SRS NFR-02…05) are goals, measured by benchmarks.
- A11. The board is a classic ESP32-WROOM-32 DevKit (`esp32dev`) until the real model is known.
- A12. The allocation core is C++17, built with CMake on the PC and PlatformIO (Arduino) on the board (ADR-0003, owner decision 2026-12-15).

## 3. Scope

| Tier | In scope |
|---|---|
| **Required (Phase 1)** | Contract I/O and validation; generator; discrete-event simulator; `marginal_cost` with capacity filter; baselines `round_robin`, `nearest_car`, `look_eta`; ablation; end-of-run checker; overload and outage scenarios; C++ core for PC and ESP32 (C ABI + ctypes, PlatformIO) with Python reference oracle, golden-vector and differential parity, mock board and Wokwi; USB serial + WiFi links with fallback; equivalence report; hand-solved golden; CI on Linux and Windows; one-click scripts; generated results and README map; minimal replay GUI |
| **Quality (Phase 2)** | Full GUI with per-car timeline and decision-trace panel; `elevsim explain`; paired win counts and ablation across profiles and loads; mutation testing |
| **Main story (Phase 3)** | Capacity curves per profile; what-if table; `CAPACITY.md` generated |
| **Optional** | GUI comparison mode on GitHub Pages; idle-car parking variant; class-repo export |
| **Out of scope** | BLE link (the interface allows it later); free-insertion routing; ML/RL dispatching; real elevator I/O |

**Slip rule [DECISION]:** if Sprint 2 slips, the minimal GUI (C10) moves to Phase 2 first. The parity cards (C8/C9) are never cut.

## 4. Risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| C++ toolchains diverge (MSVC, GCC, Xtensa GCC) or PlatformIO build fails | Medium | High | Integer-only core, no UB, sanitizers; golden vectors on every OS; C2 spike first; fallback to ESP-IDF build (ADR-0003) |
| Extra cost of a C++ core + Python oracle | Certain | Medium | About +3 sessions, planned in ROADMAP; slip rule moves C10 first |
| No C++ compiler on a developer machine | High | Medium | Documented prerequisite (MSVC Build Tools or llvm-mingw); CI builds everything |
| ESP32 runs out of RAM or time on big snapshots | Medium | Medium | Compact arrays; 32 KiB cap + logged fallback; measure in C9 / HW |
| Board arrives late | High | Low | Mock board + native `elevcore_host` + Wokwi; HW card blocks nothing |
| WiFi fails in class | Medium | High | Phone hotspot (2.4 GHz); USB serial backup; local fallback never freezes |
| Phase 1 by Dec 24 is tight | Medium | High | Card order, minimal GUI, slip rule, every phase submittable |
| Cross-OS libm differences | Low | Medium | Golden byte compare on both OS; integer formatting |
| Speed target missed | Medium | Low | Per-car plan cache; profiling; process pool for sweeps |
| mutmut has no Windows support | Certain | Low | Linux CI job; WSL locally |
| Contract ambiguities | Medium | Medium | ADRs; lecturer questions §6 |

## 5. Milestones

| Milestone | Date | Content | Tag |
|---|---|---|---|
| M0 | 2026-12-15 | Repository + planning docs | — |
| M1 (Phase 1) | 2026-12-24 | Strong submission: all 12 spec items covered, CI green | `v0.1.0` |
| HW | when the board arrives | Real-board parity over USB and WiFi, round-trip numbers | (patch tag) |
| M2 (Phase 2) | 2026-12-31 [ASSUMPTION] | Quality and explanation | `v0.2.0` |
| M3 (Phase 3) | 2027-01-07 [ASSUMPTION] | Capacity and what-if | `v0.3.0` |

Dates after Dec 24 move with the official deadline. Session cards are in [ROADMAP.md](ROADMAP.md).

## 6. Open questions for the lecturer (current working assumption)
1. **Retry chain.** May the original request keep only its ASSIGN row, with `<id>-retry<k>` as the new id? *WA: yes; time is measured from the first call.*
2. **Leaving time.** Does "the same time is used for leaving" mean one draw per passenger for both boarding and leaving? *WA: yes.*
3. **RNG.** The contract says "same seed ⇒ same run in any simulator" but names no RNG algorithm. *WA: we document ours (ADR-0009) and propose it to the class.*
4. **CSV format.** What time precision, and what output row order? *WA: 3 decimals; chronological, ties in processing order.*
5. **Doors already open.** What is PICKUP when the doors are already open at call time? *WA: the call time.*
6. **Weight.** Should passenger weight be modelled? *WA: a fixed 75 kg per passenger.*
7. **Final allocation.** Does it also hold when a car fails? *WA: yes; passengers call again with new ids.*
8. **Board protocol.** Is a stateless board protocol acceptable instead of the contract's stateful `ElevatorState` flow? *WA: yes, as an internal protocol.*
9. **Floor distance.** Is it the difference of floor numbers, even when a number such as 13 is skipped? *WA: yes.*
10. **Demo network.** Is a phone hotspot acceptable for the WiFi demo, with USB serial as backup? *WA: yes.*

## 7. Working agreement [DECISION]
- **Git:** one branch and one PR per card. The PR is merged once CI is green, followed by a 3-line summary of what changed, then the next card.
- **Paths:** the repository lives at `C:\dev\I2SE-Ex3-SmartElevator` (ASCII, outside OneDrive).
- **Contract:** the original `CONTRACT.md` in OneDrive is kept. The contract files are frozen.

## 8. Change log
- **2026-12-15, Option B (owner decision).**
  - **What changed.** The shared allocation core moves from MicroPython-compatible Python to **C++17** (`core/`). The same source is compiled for the PC and for the ESP32:
    - PC: a shared library with a C ABI, loaded by `elevsim.corelib` through ctypes;
    - board: PlatformIO firmware.
  - **Unchanged.** Python keeps the simulator, generator, checker, experiments, reports and GUI.
  - **Test oracle.** `tests/reference/` is a test-only Python transcription of `ALGORITHM.md`. It produces golden vectors and runs in differential tests.
  - **Card changes.** C2 becomes the C++ core spike (2 sessions). C3, C5 and C14 grow by about half a session each. C4 moves into Sprint 2.
  - **Unchanged targets.** The Dec 24 target and the slip rule stay; the slip rule is now likely to trigger.
  - **The Option A spike** (MicroPython, passed) is recorded in ADR-0003. It is kept unmerged on the local branch `feat/c02-micropython-parity`.
