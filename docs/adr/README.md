# Architecture Decision Records

Each file records one real decision: its context, the options, the decision and its consequences. Status is `Accepted` unless noted.

| ADR | Decision |
|---|---|
| [0001](0001-layered-architecture-pure-core.md) | Ports and adapters around a pure shared core |
| [0002](0002-discrete-event-simulation-integer-ms.md) | Discrete-event simulation on an integer-millisecond clock |
| [0003](0003-shared-cpp-core.md) | One C++ core for the PC and the ESP32 (Option B); C ABI + ctypes; PlatformIO |
| [0004](0004-stop-ordering-directional-sweep.md) | Stop ordering by a directional sweep owned by the core; brake-point retargeting |
| [0005](0005-allocation-marginal-cost.md) | Marginal-cost allocation, baselines, ablations, tie-breaking |
| [0006](0006-stop-sequence-doors-boarding.md) | Stop sequence: doors, alight then board, boarding window, full car |
| [0007](0007-capacity-persons-and-weight.md) | Capacity from persons and a fixed passenger weight |
| [0008](0008-retries-full-car-and-outage.md) | Retries: id scheme, timing, honest metric, guards |
| [0009](0009-randomness-and-determinism.md) | Randomness, determinism and tie-breaking |
| [0010](0010-out-of-service-policy.md) | Car out of service |
| [0011](0011-stateless-board-protocol.md) | Stateless board, versioned NDJSON protocol |
| [0012](0012-transports-timeouts-fallback.md) | Transports, timeouts, fallback, mock board, Wokwi |
| [0013](0013-elevatorstate-in-trace-only.md) | `ElevatorState` only in the internal trace |
| [0014](0014-gui-static-replay-viewer.md) | GUI as a static HTML/canvas replay viewer |
| [0015](0015-tooling-quality-gates-ci.md) | Tooling, quality gates and CI |
| [0016](0016-experiment-design.md) | Experiment design: paired runs, win counts, ablations |
| [0017](0017-capacity-divergence-criterion.md) | Capacity: the divergence criterion and the search |
| [0018](0018-live-browser-simulation.md) | Live simulation in the browser: the core in WebAssembly, byte parity with Python |
