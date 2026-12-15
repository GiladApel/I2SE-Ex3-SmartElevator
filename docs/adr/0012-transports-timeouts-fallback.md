# ADR-0012: Transports, timeouts, fallback, mock board, Wokwi

- Status: Accepted
- Date: 2026-12-15

## Context
- The demo link must be WiFi or BLE [SPEC], and WiFi over TCP is chosen [DECISION].
- The board arrives later.
- A demo must never freeze because of the board.

## Decision
**Transports.** All implement `Transport.call(msg: dict, timeout_ms: int) -> dict`:
- `LoopbackTransport`: in process. Calls the C++ `elevcore_handle` through `elevsim.corelib` (ctypes), with a JSON round trip.
- `TcpTransport`: WiFi. The board is the server on port 4242, found via mDNS `elevcore.local` or `--host`.
- `SerialTransport`: USB at 115200 baud, same NDJSON lines.
- `SubprocessTransport`: the native `elevcore_host`, which is the same C++ core and NDJSON loop as the firmware's serial mode, built for the PC. Used in CI.

BLE can be added later as another `Transport`, with no change to callers.

**Mock board.** A TCP server on the PC runs the same C++ handler through `corelib`, so the whole hardware path runs without a board.

**`RemoteAllocator(transport, local)`:**
- **Timeouts:** connect 2 s; each call 500 ms, with one retry on the same `seq`. Stale replies are dropped.
- **Circuit breaker:** after 3 consecutive failures, the next 50 requests use the local core, then one probe tries the board again.
- **Fallback:** any failure sends that request to the local core. Failures are a timeout, a disconnect, an `error` reply, or an invalid answer (for example a car that does not serve both floors). The trace and summary record each fallback with its reason.
- **Parity:** it always computes the local decision too, so every remote run is also a parity check that counts mismatches.

**The simulated clock is paused during a remote call**, so link latency never changes results.

**Board boot mode.**
- WiFi if `secrets.h` has credentials and the network comes up within 10 s; otherwise a serial loop.
- The board joins only 2.4 GHz WiFi, through a phone hotspot that the PC also joins.

**Wokwi** (VS Code extension running the PlatformIO `firmware.bin`, private gateway, `[[net.forward]]` to port 4242) is an optional demo fallback, verified in C9.

## Consequences
- CI exercises every layer except the radio and USB. The real board is an add-on step that blocks nothing.
- When fallbacks occur, results stay identical to PC-only runs. The parity report shows how many requests the board actually served.
