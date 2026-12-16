# Design — Smart Elevator Allocation (Ex3)

This document gives the high-level design (spec item 3) and the low-level design (spec item 4). The decisions behind it are in [`adr/`](adr/README.md). The class contract is in [`CONTRACT.md`](CONTRACT.md) and is frozen.

## 1. Components (PC + ESP32)

```mermaid
flowchart LR
  subgraph PC["PC (CPython 3.12+)"]
    CLI[elevsim CLI]
    GEN[Generator]
    IO[Contract I/O + validation]
    SIM[DES engine]
    ALLOC{{Allocator interface}}
    LOCAL[LocalAllocator]
    RR[RoundRobin]
    REMOTE[RemoteAllocator]
    TR[[Transport: Loopback / TCP / Serial / Subprocess]]
    CHK[Invariant checker]
    MET[Metrics + experiments]
    REP[Report: tables, charts, README]
    TRACE[(trace.jsonl, summary.json)]
    OUT[(output.csv)]
    CORE1[elevcore C++ via corelib ctypes]
  end
  subgraph ESP32["ESP32 (PlatformIO, Arduino)"]
    FW[firmware: WiFi TCP server / serial loop]
    CORE2[elevcore C++ - same sources]
  end
  GUI[Static web replay viewer]

  CLI --> GEN --> IO
  CLI --> SIM
  IO --> SIM
  SIM --> ALLOC
  ALLOC --- LOCAL & RR & REMOTE
  LOCAL --> CORE1
  REMOTE --> TR -->|NDJSON over WiFi / USB| FW --> CORE2
  REMOTE -->|parity + fallback| LOCAL
  SIM --> OUT & TRACE
  OUT --> CHK
  OUT --> MET --> REP
  OUT & TRACE --> GUI
```

**Dependency rule.** `gui`, `firmware` → `elevsim` → `elevcore` → nothing (ADR-0001).

**`elevcore`.** The shared core, written once in C++17 (`core/`, ADR-0003). It is integer-only and pure. One source is built by CMake into a shared library with a C ABI for the PC, and by PlatformIO into the ESP32 firmware. It holds every piece of domain logic that must be the same on the PC and on the board:
- the stop order (`route`),
- predicted times (`route`),
- car choice (`strategies`),
- the board message handler (`protocol`).

**`elevsim`.** Everything with I/O, floats, randomness or a clock.

## 2. Deployment

```mermaid
flowchart LR
  subgraph Laptop["Laptop (Windows)"]
    S[elevsim simulate --remote tcp:elevcore.local]
    M[mock board - optional]
    B[browser: gui/index.html]
  end
  subgraph Phone["Phone hotspot (2.4 GHz)"]
  end
  subgraph Board["ESP32 DevKit (WROOM-32) [ASSUMPTION]"]
    F[PlatformIO firmware: elevcore C++ + WiFi/serial loop]
  end
  S -- WiFi TCP :4242 --> Phone -- WiFi --> F
  S -. USB serial 115200 (fallback / bench) .-> F
  S -. loopback / mock / Wokwi (no board) .-> M
```

**Network.**
- The board joins **2.4 GHz** WiFi only. Campus WiFi is not suitable, so a phone hotspot connects both the PC and the board.
- Credentials live in the git-ignored `firmware/include/secrets.h`; `firmware/include/secrets.example.h` is committed. Flashing and Wokwi: [FLASHING.md](FLASHING.md).

**Paths.** Repository and build paths are ASCII only. The repo lives at `C:\dev\I2SE-Ex3-SmartElevator`, outside OneDrive.

**When no board is present:**
- `LoopbackTransport` runs in-process, for unit and integration tests.
- The mock board is a TCP server running the same `elevcore`.
- `elevcore_host`, the native build of the board loop, runs as a subprocess in CI.
- Wokwi is an optional demo fallback.

## 3. PC↔ESP32 protocol (ADR-0011, ADR-0012)

| Aspect | Rule |
|---|---|
| Framing | UTF-8 NDJSON, one object per line, max 32 KiB per line |
| Envelope | `{"v":1, "type":..., "seq":n, ...}`; replies echo `seq`; a stale `seq` is dropped |
| Versioning | `v` is the protocol version. The board answers `error/bad_message` to an unknown `v`. `hello_ok` reports `proto` and `core_hash`, the sha256 of the C++ core sources the firmware was built from. The PC records a warning in the trace (`link` → `connected`) if it differs from `core/`. |
| Handshake | `hello` → `hello_ok`; `configure {config_id, cars:[...]}` → `configure_ok` |
| Allocation | `allocate {config_id, now_ms, strategy, request, cars}` → `allocation {response, costs_ms, compute_us}`. `request` and `response` are the contract `Request` and `Response`, verbatim. |
| Errors | `error {code: bad_message \| unknown_config \| too_large \| internal, detail}`. On `unknown_config` the PC reconfigures and retries once. |
| Timeouts | Connect 2 s; call 500 ms + 1 retry; circuit breaker after 3 consecutive failures (local for 50 requests, then probe) |
| Fallback | Any failure → local core for that request; recorded in trace and summary with its reason |
| Determinism | The simulated clock is paused during the call, so latency never changes results |

**Static car config.** Sent once in `configure`:

```json
{"id":"E1","floors":[-2,-1,0,1,2],"capacity":13,"door_open_ms":2000,"door_close_ms":2500,
 "board_mean_ms":1200,"travel_ms":[0,3651,5164,6417,7667],"brake_ms":[0,1825,2582,3750,5000]}
```

`travel_ms` and `brake_ms` are indexed by floor distance, from 0 up to the car's span. The values shown are E1 of the contract example (v = 0.8, a = 0.3). Distances 1–2 follow the triangle profile, and distances of 3 and more the trapezoid.

**Car snapshot.** One compact array per car in each `allocate`. It is ordered as the cars are in the config:

| Index | Field | Meaning |
|---|---|---|
| 0 | `mode` | 0 IDLE, 1 MOVING, 2 OPEN (opening or dwelling; boarding window open), 3 CLOSING, 4 OUT_OF_SERVICE |
| 1 | `floor` | current floor; for MOVING, the departure floor |
| 2 | `dir` | −1, 0, +1 (sweep direction) |
| 3 | `t_ms` | MOVING: departure time. OPEN: estimated dwell end, using the mean. CLOSING: doors-closed time. OUT: outage end. IDLE: 0. |
| 4 | `target` | MOVING: current target floor; otherwise equal to `floor` |
| 5 | `aux_ms` | OPEN: doors-open time; otherwise 0 |
| 6 | `waiting` | `[[src, dst], ...]` in assignment order |
| 7 | `onboard` | `[dst, ...]` in boarding order |

The schema is [`schemas/protocol.schema.json`](../schemas/protocol.schema.json). It is final since C8; a change needs a new `v`. The snapshot contains no drawn random values (ADR-0009). The local path encodes and decodes the same arrays, so both paths share one code path.

## 4. Simulation model

### 4.1 Time and events (ADR-0002, ADR-0009)
- **Time:** integer ms.
- **Event heap key:** `(t_ms, phase, order, seq)`.
  - phase: 0 = OUTAGE_END, 1 = car events, 2 = OUTAGE_START, 3 = CALL.
  - order: the car's index for car events; the file order for original calls, then the creation order of retries.
- **Stale events:** a per-car `gen` counter invalidates them (after a retarget, an extended dwell, or an outage).

| Event | Effect |
|---|---|
| `CALL(req)` | Allocate → ASSIGN row. Add the passenger to the car's waiting list. Then, depending on the car's mode: IDLE → act (open, or depart); OPEN at the same floor with a matching direction → board now; MOVING → maybe retarget. |
| `ARRIVE(car, floor)` | Doors start opening → schedule `DOORS_OPENED` at `+door_open_ms` |
| `DOORS_OPENED(car)` | Alight (DROPOFF rows), then board (PICKUP rows) while there is room; bounce the rest (retries). Schedule `DWELL_DONE` at `+ Σ per-passenger ms`. |
| `DWELL_DONE(car)` | Doors start closing → schedule `DOORS_CLOSED` at `+door_close_ms` |
| `DOORS_CLOSED(car)` | `route.plan`: next stop here → reopen; elsewhere → depart (schedule `ARRIVE` at `+travel_ms[d]`); no tasks → IDLE |
| `OUTAGE_START(car)` / `OUTAGE_END(car)` | ADR-0010 |

Departures and retargets are actions, not events. Each is logged in the trace as a `car_event`.

### 4.2 Car state machine

```mermaid
stateDiagram-v2
  [*] --> IDLE
  IDLE --> OPENING: assigned at own floor
  IDLE --> MOVING: assigned elsewhere / depart
  MOVING --> MOVING: retarget (before brake point)
  MOVING --> OPENING: ARRIVE
  OPENING --> DWELL: DOORS_OPENED (rows emitted)
  DWELL --> DWELL: late boarder (window open)
  DWELL --> CLOSING: DWELL_DONE
  CLOSING --> OPENING: DOORS_CLOSED, next stop here (reopen)
  CLOSING --> MOVING: DOORS_CLOSED, next stop elsewhere
  CLOSING --> IDLE: DOORS_CLOSED, no tasks
  MOVING --> OUT_OF_SERVICE: OUTAGE_START (after committed stop + evacuation)
  IDLE --> OUT_OF_SERVICE: OUTAGE_START
  OUT_OF_SERVICE --> IDLE: OUTAGE_END
```

### 4.3 Stop ordering and stop rules
- **Stop ordering:** the directional sweep with phases A, turnaround, B and C, plus brake-point retargeting (ADR-0004).
- **Stop sequence:** doors, alight then board, the boarding window, a full car still stops (ADR-0006).
- **Capacity:** `min(max_persons, ⌊max_weight_kg/passenger_kg⌋)`, with `passenger_kg` = 75 by default (ADR-0007).
- **Retries and guards:** ADR-0008. **Outages:** ADR-0010. **Boarding draws:** ADR-0009.

## 5. Low-level design

```mermaid
classDiagram
  direction LR
  class CarSnapshot {
    +mode: int
    +floor: int
    +dir: int
    +t_ms: int
    +target: int
    +aux_ms: int
    +waiting: list
    +onboard: list
    +from_list(a: list) CarSnapshot
    +to_list() list
  }
  class CarStatic {
    +idx: int
    +eid: str
    +floors: list
    +capacity: int
    +door_open_ms: int
    +door_close_ms: int
    +board_mean_ms: int
    +travel_ms: list
    +brake_ms: list
    +serves(floor: int) bool
  }
  class Plan {
    +stops: list
    +pickup_ms: list
    +drop_ms: list
    +max_load_between(i: int, j: int) int
  }
  class route {
    <<module>>
    +plan(car: CarStatic, snap: CarSnapshot, now_ms: int, extra: list) Plan
    +departure_direction(car: CarStatic, snap: CarSnapshot, floor: int) int
    +can_retarget(car: CarStatic, snap: CarSnapshot, floor: int, now_ms: int) bool
  }
  class strategies {
    <<module>>
    +allocate(name: str, cars: list, snaps: list, src: int, dst: int, now_ms: int) Decision
  }
  class Decision {
    +car_idx: int
    +costs_ms: list
    +candidates: list
    +capacity_relaxed: bool
  }
  class protocol {
    <<module>>
    +handle(msg: dict, session: Session) dict
  }
  route ..> CarStatic
  route ..> CarSnapshot
  route --> Plan
  strategies ..> route
  strategies --> Decision
  protocol ..> strategies
```

```mermaid
classDiagram
  direction LR
  class Allocator {
    <<interface>>
    +allocate(req: Request, snaps: list, now_ms: int) Decision
  }
  class LocalAllocator {
    +__init__(strategy: str, cars: list)
  }
  class RoundRobin {
    +__init__(cars: list)
  }
  class RemoteAllocator {
    +__init__(transport: Transport, local: LocalAllocator, timeouts: LinkConfig)
    +stats() LinkStats
  }
  class Transport {
    <<interface>>
    +call(msg: dict, timeout_ms: int) dict
    +close() None
  }
  class Simulator {
    +__init__(config: BuildingConfig, run: RunConfig, allocator: Allocator)
    +run(requests: list) RunResult
  }
  class RunResult {
    +output_rows: list
    +trace: list
    +summary: dict
  }
  class Checker {
    +check_run(config: BuildingConfig, requests: list, output_rows: list) list
  }
  class Generator {
    +generate(config: BuildingConfig, profile: TrafficProfile, k: int) list
  }
  class ContractIO {
    +load_config(path: Path) BuildingConfig
    +read_requests(path: Path, config: BuildingConfig) list
    +write_output(path: Path, rows: list) None
    +parse_ms(text: str) int
    +format_ms(ms: int) str
  }
  class Motion {
    +build_tables(elevator: ElevatorSpec) tuple
  }
  Allocator <|.. LocalAllocator
  Allocator <|.. RoundRobin
  Allocator <|.. RemoteAllocator
  RemoteAllocator --> Transport
  RemoteAllocator --> LocalAllocator
  Transport <|.. LoopbackTransport
  Transport <|.. TcpTransport
  Transport <|.. SerialTransport
  Transport <|.. SubprocessTransport
  Simulator --> Allocator
  Simulator --> RunResult
```

### Main public API

| Module | Public API | Notes |
|---|---|---|
| `elevcore` model (`core/include/elevcore/model.hpp`) | `CarStatic`, `CarSnapshot` structs, snapshot codec, mode/dir constants | C++17, integer-only |
| `elevcore` route (`route.hpp`) | `plan(car, snap, now_ms, extra) -> Plan`, `departure_direction(...)`, `can_retarget(...)` | `extra` adds a hypothetical passenger |
| `elevcore` strategies (`strategies.hpp`) | `allocate(name, cars, snaps, src, dst, now_ms) -> Decision` | `marginal_cost`, `selfish`, `no_capacity_filter`, `look_eta`, `nearest_car` |
| `elevcore` protocol (`protocol.hpp`) + C ABI (`elevcore_c.h`) | `handle(msg, session, reply)`; `elevcore_handle(const char*, char*, int32_t)`, `elevcore_core_hash()` | Same code on board, host, mock and loopback |
| `elevsim.corelib` | `load() -> CoreLib`; `CoreLib.session() -> Session` (`.handle_text`, protocol); `CoreLib.car_planner(car) -> CarPlanner` (`.plan(snap, now_ms, extra) -> dict`, typed C ABI); `.core_hash() -> str` | ctypes wrapper; the only door from Python to the core; refuses a stale library |
| `elevsim.contract` | `load_config(path) -> BuildingConfig`, `validate_config(obj) -> list[str]`, `read_requests(path, config) -> list[Request]`, `write_requests(path, reqs)`, `write_output(path, rows)`, `parse_ms(text) -> int`, `format_ms(ms) -> str` | Schema + contract §13 rules; strict CSV |
| `elevsim.motion` | `build_tables(spec) -> (travel_ms, brake_ms)`, `effective_capacity(spec, passenger_kg) -> int` | Only place with motion floats |
| `elevsim.traffic` | `load_profile(path) -> TrafficProfile`, `generate(config, profile, k) -> list[Request]` | Poisson; servable pairs only (`elevsim.gen`: uniform) |
| `elevsim.sim.engine` | `Simulator(config, run, allocator).run(requests) -> RunResult` | Single-threaded |
| `elevsim.alloc` | `LocalAllocator(strategy, cars)`, `RoundRobin(cars)`, `RemoteAllocator(transport, local, link_cfg)` | One `allocate` signature |
| `elevsim.transport` | `LoopbackTransport()`, `TcpTransport(host, port)`, `SerialTransport(port, baud)`, `SubprocessTransport(argv)`, `serve_mock(port)` | All implement `call` / `close` |
| `elevsim.check` | `check_run(config, requests, rows) -> list[Violation]` | Runs at the end of every CLI run |
| `elevsim.metrics` | `passenger_metrics(requests, rows) -> list[PassengerTime]`, `summarize(...) -> dict` | Chains via the retry id scheme |
| `elevsim.experiments` | `load_experiment(path)`, `run_cells(exp, cells, jobs) -> list[CellRun]`, `compare(exp, runs) -> dict`; `stats.sign_test`, `stats.tally`; `capacity_search(...)` (Phase 3) | Process pool |
| `elevsim.report` | `build_all(results_dir) -> None` | Charts, tables, README sections, deliverables map |
| `elevsim.cli` | `main(argv) -> int` | Commands in §7 |

## 6. Sequence diagrams

### 6.1 Request in PC-only mode

```mermaid
sequenceDiagram
  participant Q as Event heap
  participant S as Simulator
  participant A as LocalAllocator
  participant C as elevcore.strategies
  participant R as elevcore.route
  Q->>S: CALL(R7) at t
  S->>S: build snapshots (estimates only)
  S->>A: allocate(R7, snaps, t)
  A->>C: allocate("marginal_cost", cars, snaps, src, dst, t)
  loop each car (config order)
    C->>R: plan(car, snap, t) [cached] and plan(car, snap, t, extra=[src,dst])
    R-->>C: predicted drop times, loads
  end
  C-->>A: Decision(car, costs, candidates)
  A-->>S: Decision
  S->>S: ASSIGN row, add to waiting, trace decision
  S->>S: idle → depart / open; moving → retarget if before brake point
```

### 6.2 Request in hardware-in-the-loop mode

```mermaid
sequenceDiagram
  participant S as Simulator (clock paused)
  participant RA as RemoteAllocator
  participant L as LocalAllocator
  participant T as TcpTransport
  participant B as ESP32 (firmware + elevcore)
  S->>RA: allocate(R7, snaps, t)
  RA->>L: allocate(...) (parity reference)
  RA->>T: {"v":1,"type":"allocate","seq":42,...}
  T->>B: line over WiFi
  alt reply in time
    B-->>T: {"type":"allocation","seq":42,"response":{...},"costs_ms":[...]}
    T-->>RA: reply
    RA->>RA: validate (serves src/dst), compare with local → parity record
    RA-->>S: board's Decision
  else timeout / error / disconnect
    RA->>T: one retry (same seq)
    RA->>RA: still failing → fallback, breaker count++
    RA-->>S: local Decision (source=fallback, reason)
  end
  S->>S: ASSIGN row, continue (latency never affects results)
```

## 7. CLI

| Command | Purpose |
|---|---|
| `elevsim validate CONFIG [--requests F] [--output F]` | Schema + contract §13 rules; CSV format |
| `elevsim generate --config C --traffic P [--load L] [--k K] --out F` | Request file from contract JSON + traffic profile |
| `elevsim simulate --run RUNCFG` or `--config C --requests F --strategy S [--remote URI] --out DIR` | Run; writes `output.csv`, `trace.jsonl`, `summary.json`; **runs the checker** |
| `elevsim check --config C --requests F --output F` | Invariant checker alone |
| `elevsim metrics DIR` | Metrics from a run directory |
| `elevsim explain DIR REQUEST_ID` | One passenger's journey (call, pickup, bounce, retry, dropoff) and the cost table of each decision, as the viewer shows it |
| `elevsim compare --experiment E [--jobs J] [--out DIR]` | Paired runs, win counts, sign test, ablation; exits 1 on a checker violation |
| `elevsim parity --config C --requests F [--strategy S] --targets local,loopback,host,mock[,serial:COM5][,tcp:HOST]` | Equivalence report → `results/parity/` (Markdown + JSON, `summary.schema.json#/$defs/Parity`); exits 1 unless every target answers every call identically |
| `elevsim board serve-mock [--port 4242]` / `elevsim board ping URI` | Mock board / link check (protocol version, core hash match, round trip) |
| `elevsim capacity --experiment E` | Phase 3 capacity search |
| `elevsim report [--check] [--scenarios [ID ...]]` | Regenerate the README sections (deliverables map, results, hardware, conclusion), the results chart and `gui/evidence.json`; `--scenarios` first rebuilds the viewer's runs; `--check` only reports stale files (exit 1) |
| `elevsim export-class --out DIR` | Optional class-repo export |

Remote URIs: `loopback`, `host[:PATH]` (native `elevcore_host`), `mock[:port]`, `tcp:HOST[:PORT]`, `serial:PORT`.

## 8. Internal data formats
These formats are ours, never the contract's. Every schema sets `additionalProperties: false`.

| File | Schema | Content |
|---|---|---|
| Run config (`configs/runs/*.json`) | [`run-config.schema.json`](../schemas/run-config.schema.json) | Contract config path, requests path, strategy, `passenger_kg`, outages, remote link, limits, output dir |
| Traffic profile (`configs/traffic/*.json`) | `run-config.schema.json#/$defs/TrafficProfile` | Shares incoming/outgoing/inter-floor, rate, duration |
| Experiment (`configs/experiments/*.json`) | `run-config.schema.json#/$defs/Experiment` | Building, profiles, loads, replicates, strategies, proposed, duration, outages, limits |
| Experiment results (`results/experiments/<name>/`) | `summary.schema.json#/$defs/Comparison` | `cells.csv` (one row per cell × strategy) and `comparison.json` (win counts, sign tests) |
| Trace (`trace.jsonl`) | [`trace.schema.json`](../schemas/trace.schema.json) | One record per line: `run_header`, `car_event` (with contract `ElevatorState`), `decision`, `bounce`, `link`, `run_end` |
| Summary (`summary.json`) | [`summary.schema.json`](../schemas/summary.schema.json) | Metrics, counts, check result, parity, `env` (excluded from determinism) |
| Protocol | [`protocol.schema.json`](../schemas/protocol.schema.json) | §3 |

Example run config:

```json
{
  "run_config_version": 1,
  "name": "ariel-up-peak-marginal",
  "contract_config": "configs/buildings/example.config.json",
  "requests": "data/requests/ariel_up_peak_k0.csv",
  "strategy": "marginal_cost",
  "passenger_kg": 75,
  "outages": [{"elevator_id": "E1", "start_s": 600, "end_s": 1200}],
  "remote": {"uri": "tcp:elevcore.local:4242", "timeout_ms": 500, "retries": 1},
  "limits": {"max_retries_per_passenger": 20, "drain_horizon_s": 7200},
  "output_dir": "results/runs/ariel-up-peak-marginal"
}
```

Example decision record in `trace.jsonl`:

```json
{"type":"decision","t_ms":3000,"request_id":"R2","strategy":"marginal_cost","source":"local",
 "chosen":"B","capacity_relaxed":false,
 "candidates":[
  {"elevator_id":"A","eligible":true,"pickup_eta_ms":6000,"dropoff_eta_ms":11000,"own_time_ms":8000,"delay_others_ms":8000,"cost_ms":16000},
  {"elevator_id":"B","eligible":true,"pickup_eta_ms":7000,"dropoff_eta_ms":12000,"own_time_ms":9000,"delay_others_ms":0,"cost_ms":9000}]}
```

## 9. Concurrency
- The engine is single-threaded and deterministic.
- A remote call blocks the engine, so the simulated clock is paused.
- The mock board runs in its own thread or process, behind the transport boundary.
- Experiments run cells in a process pool. Each cell is an independent, deterministic run, and results are merged in a fixed order (cell key sort).
- The GUI replays files after the run, so it never touches the engine.

## 10. Firmware and hardware practicalities

**Board image.**
- PlatformIO project `firmware/` (`espressif32`, framework `arduino`, board `esp32dev`). It links `core/` as a library together with ArduinoJson 7 (same pinned version as the PC build). `core_hash` is baked in at build time.
- Flashing: `scripts/flash` runs `pio run -t upload`, which writes one `firmware.bin`. Secrets come from the git-ignored `firmware/include/secrets.h`.

**Boot modes.**
- WiFi + TCP server on port 4242, with mDNS name `elevcore`, if `secrets.h` exists and the network comes up within 10 s.
  - A new TCP client replaces the old one, because the board may never notice that the PC dropped a socket.
  - The `wokwi` build env compiles in the simulator's `Wokwi-GUEST` network instead.
- The serial NDJSON loop on USB at 115200 baud always runs, as the bench path and the fallback. Non-JSON lines are ignored (boot log noise, status lines).
- Both loops and `elevcore_host` split bytes into lines with the same `elevcore::LineReader`. It caps a line at 32 KiB + 1 byte, so an oversized line still gets an answer, `too_large`.

**Hardware checklist** (repeated in the flashing guide):
- 2.4 GHz phone hotspot.
- A USB data cable; CP210x/CH340 driver on Windows.
- ASCII-only paths.
- Secrets file not committed.
- Measure the round trip, median and max, with `elevsim parity`.
