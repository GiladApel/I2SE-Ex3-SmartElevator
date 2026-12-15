# ADR-0003: One C++ allocation core for the PC and the ESP32 (Option B)

- Status: Accepted, 2026-12-15 (revised the same day). This replaces the earlier Option A decision, which was MicroPython.
- Owner decision [DECISION]: "The allocation core shared by the PC and the ESP32 should be written in C++, compiled from the same source for both."

## Context
- The PC and the ESP32 must make identical decisions for the same input. The proof must be an automated test, and the algorithm must not be written twice [DECISION].
- The simulator, generator, checker, experiments, reports and GUI stay in Python [DECISION].
- Board budget: at most 50 ms of compute per allocation (SRS NFR-04).

## Options
- **A. MicroPython.** One Python core, run in CPython on the PC and in MicroPython on the board. The spike passed (results below). The switch is a scope and quality choice by the owner: a native core is faster on the board, is a standard embedded stack, and is stronger as an engineering submission.
- **B. C++.** One C++ core, compiled for the PC (a shared library loaded by Python) and for the ESP32 (PlatformIO firmware). **Chosen.**

## Decision

### Core
- `core/` is a C++17 library, namespace `elevcore`. It contains:
  - `model` — static and dynamic car state, snapshot codec;
  - `route` — sweep ordering and time prediction (ADR-0004);
  - `strategies` — car choice (ADR-0005);
  - `protocol` — the NDJSON message handler (ADR-0011), using **ArduinoJson 7** at the same pinned version on both targets.
- One source tree. CMake builds it for the PC; PlatformIO builds it as a library for the board (`core/library.json`).

**Core rules.** Enforced by compiler flags, a source-lint test and the parity tests.

| Rule | Why |
|---|---|
| Integer arithmetic only, with `int32_t`/`int64_t`. No `float` or `double`, no `long` | ESP32 floats are single precision; `long` is 32-bit on Windows and ESP32 but 64-bit on Linux |
| No undefined behaviour: `-Wall -Wextra -Werror`, UBSan + ASan in Linux CI | Optimizers on GCC-Xtensa, GCC, Clang and MSVC must not diverge |
| No iteration over unordered containers. `std::sort` only with a total-order key, or `std::stable_sort` | Same order on every compiler |
| No exceptions in the core, no RTTI. Errors are return codes | Firmware builds may disable them; behaviour stays the same |
| No I/O, clock or randomness in the core | Pure: the host supplies `now_ms` and the snapshots |

### PC binding: a C ABI loaded with `ctypes`
- `elevcore_handle(const char* msg, char* reply, int32_t cap) -> int32_t` is the protocol handler. It is the same code path the board runs.
- `elevcore_core_hash() -> const char*` returns the sha256 of the core sources, baked in at build time.
- **Typed fast path for planning (C4).** The simulator plans through `elevcore_car_new` / `elevcore_car_plan`: a car is decoded once, then each plan passes flat `int32_t`/`int64_t` arrays, with no JSON on the hot path. Measured effect: a JSON-per-call `plan` cost about 104 µs and the 10k-request benchmark took 7.8 s; with the typed path the benchmark takes 2.6–2.9 s (NFR-02 target < 5 s).
- The Python side is `elevsim.corelib`. It loads `build/core/elevcore.dll` / `libelevcore.so` (override with `ELEVCORE_LIB`).
- **Why not pybind11:** one compiled extension per Python version and OS; a compiler needed at `pip install`; a heavier build on Windows.
- **Why not a subprocess:** it is too slow inside the event loop. A native stdio host, `elevcore_host`, is still built, to test the board's NDJSON loop on the PC.

### Board
- `firmware/` is a PlatformIO project: `espressif32`, framework `arduino`, board `esp32dev` [ASSUMPTION: classic ESP32]. It links `core/` as a library.
- It provides a WiFi TCP server on port 4242 with mDNS `elevcore`, and a serial NDJSON loop on USB at 115200 baud.

### Python reference oracle
- `tests/reference/` is a slow, literal Python transcription of `docs/ALGORITHM.md`, for tests only. It starts from the C1 Python `elevcore` (`model`, `route` v0), which moves there in C2.
- It generates committed golden vectors (`tests/parity/vectors/*.json`) and runs in hypothesis-based differential tests against the C++ core.
- Two implementations exist on purpose. The production algorithm exists once, in C++. The reference is an independent oracle used as an executable specification.

### Parity chain (TESTING §4)
These targets must all choose the same car with the same `costs_ms`:
1. Python reference
2. C++ core in process (ctypes)
3. `elevcore_host` over a pipe
4. mock board over TCP
5. Wokwi running the PlatformIO firmware
6. real board over USB and WiFi

### C2 spike (go/no-go for this ADR)
1. The core builds with MSVC on Windows and with GCC and Clang on Linux in CI.
2. `ctypes` loads it on both operating systems for Python 3.12 and 3.14.
3. `pio run -e esp32dev` builds the firmware in CI.
4. The golden vectors match between the C++ core on the PC and the Python reference.

**Exit criteria:** all four green.

**C2 result: GO (2026-12-15, PR #4).**

| Check | Result |
|---|---|
| PC build, warnings as errors | llvm-mingw clang 23 (local Windows), MSVC (CI Windows), GCC and Clang (CI Linux) |
| Sanitizers | doctest and Python parity tests clean under ASan + UBSan with GCC and Clang |
| Binding | `ctypes` loads `elevcore.dll` / `libelevcore.so` on Python 3.12 and 3.14 |
| Golden vectors | 260 cases (60 `hand_4x2` + 200 contract example): Python reference == C++ via ctypes == `elevcore_host` over a pipe; plus 300 hypothesis cases |
| ESP32 build | `pio run` on `espressif32 @ 9.0.0`, `esp32dev`, Arduino. Static RAM 23,352 B (7.1%); flash 308,709 B (23.6%) |
| Same source | The firmware's baked `core_hash` `da8c5252…d318f8` equals the hash of `core/` on the PC |
| Coverage of `core/src` | ≥ 85% gate (gcovr) green |

Free heap at runtime and the round-trip time are measured on the real board (card HW).

**Fallback if the spike fails** on the board toolchain only: keep the C++ core for the PC and the board, but change the board build to ESP-IDF directly (CMake) instead of PlatformIO/Arduino. Option A (MicroPython) stays documented below as the last resort.

## Option A spike results (MicroPython v1.29.0 Unix port, 2026-12-15) — kept as a record

| Probe | CPython 3.14 | MicroPython 1.29 |
|---|---|---|
| Annotations incl. `list[int]`, `int \| None` | OK | OK (not evaluated) |
| Dict keeps insertion order | yes | **no** |
| `sorted()` stable on ties | yes | **no** |
| `isinstance(True, int)` | `True` | **`False`** |
| Big ints, floor division of negatives | OK | identical |

Result: 120 captured `allocate` messages per building, 0 mismatches between CPython and MicroPython. This work is kept unmerged on the local branch `feat/c02-micropython-parity`. The same lessons (no unordered iteration, no unstable sort, no float) carry over to the C++ rules above.

## Consequences
- Board decisions take microseconds instead of milliseconds. The ESP32 toolchain is the industry-standard one, and flashing is a single `firmware.bin`.
- **Cost**, about 3 extra sessions over Phases 1–2 (ROADMAP):
  - two build systems: CMake for the PC, PlatformIO for the board;
  - a C++ test layer (doctest + CTest, sanitizers);
  - a Python oracle to maintain alongside `route` and `strategies`;
  - mutation testing of C++ (Mull) is harder than mutmut.
- Every developer machine needs a C++ compiler, CMake and PlatformIO. `scripts/setup` installs CMake, Ninja and PlatformIO into the venv, but the Windows compiler (MSVC Build Tools or llvm-mingw) is a one-time manual install.
