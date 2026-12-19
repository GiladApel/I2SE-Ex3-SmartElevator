# ADR-0018: Live simulation in the browser

- Status: Accepted
- Date: 2026-12-17

## Context
The viewer replays recorded runs (ADR-0014). The live simulation lets a visitor watch the method work on traffic generated in the page, add a passenger, take a car out of service and bring it back, and compare ours with a baseline side by side. Three requirements constrain it:
- There is one allocation algorithm, in C++ (ADR-0003). The browser must not get a second one.
- A live run must be as trustworthy as a recorded one: the PC must be able to reproduce it.
- The page stays static on GitHub Pages, and nothing outside the repository's own code ships in it.

## Options
- **CPython in the page (Pyodide).** It would run `elevsim` unchanged, but it is about 10 MB of outside code, and the core would still need a WebAssembly build behind ctypes.
- **Port everything to JavaScript.** That gives two allocation algorithms. Rejected by ADR-0003.
- **The C++ core in WebAssembly, and the event loop in JavaScript.** Chosen. Allocation and routing stay in C++ only. The JavaScript repeats the engine's bookkeeping (events, doors, boarding, outages), and byte-parity tests against Python guard that copy.

## Decision
- **Core.** `core/` is built unchanged by Emscripten into `gui/elevcore.wasm` (about 57 KB). It is a standalone module that exports the existing C ABI (`elevcore_c.h`), with no Emscripten JavaScript glue. `gui/core.js` loads it and plays the part of `corelib`: it checks the ABI version, reads the core hash, and wraps protocol sessions and car planners.
  - The build uses the official `emscripten/emsdk` image at a pinned version (`scripts/wasm.sh`, `scripts/wasm.bat`), locally through Docker and in CI and Pages.
  - The `.wasm` is not committed. CI and the Pages workflow build it from the same commit.
- **Engine.** `gui/engine.js` transcribes `sim/engine.py` with the pieces of `motion.py`, `carmodel.py`, `contract.py` and `alloc.py` it needs. Every plan and every choice comes from the core. `gui/gen.js` transcribes `traffic.generate`, and `gui/rng.js` transcribes CPython's `random.Random`.
- **Live session.** `gui/live.js` feeds one engine, or two (ours and a baseline), the same arrivals, passengers and outages.
  - **Lookahead.** Each engine runs 30 s ahead of the shown clock, topped up in 2 s steps. The viewer then sees what comes next (doors opening, the walk to a car) exactly as in a replay, and draws the live run with the same code.
  - **Edits.** An edit at time t rolls each engine back to a checkpoint at or before t (taken every 10 s). It replays the inputs to t and adds the edit at t + 1 ms. Nothing shown before the edit changes, and the session equals one ordinary run of its final inputs.
  - **Open outages.** A car taken out of service has no end yet, so its snapshot carries no known return time. The core uses an out-of-service car's return time only when every car that serves a call is out (ADR-0010), so the viewer keeps at least one car in service. The unknown end then never decides an allocation.
- **Replay on the PC.** "Export session" writes the requests, the outages and each method's `output.csv` up to that moment. `elevsim replay live-session.json` runs the same inputs on the PC engine and checks every row; an outage still open at export ends 1 ms later in the file.
- **What the page shows.** The Live tab is the first tab and opens by default, unless the link asks for a recorded moment (`run`, `t`, `req` or `car`). It opens mid-run, five minutes into the traffic and playing (`lt` sets another start), so the building is never empty. A recorded replay opens paused at its start instead (or at `t`), so nothing of it is missed. A run loaded from files switches to the replay.
  - **Colour.** Each car has its own colour, in the same order in every building: blue, yellow, magenta, violet, orange, purple. People are grey while they walk to the call button, then take the colour of the car they were given. The order passes the colour-blind check for neighbouring cars on the stage surface, and no car colour is a status colour (green open doors, teal motion, amber and red waits). Six hues cannot all pass against each other, so identity also comes from the landing each person stands at and from the car labels.
  - **A stopped run.** When a passenger is turned away more times than the retry guard allows, that engine's run ends (the `retry_limit` guard, DESIGN.md). The page shows the stop when the clock reaches it: that building and its numbers stay at the moment it stopped, with a banner and Start over. In a comparison the other method runs on; the clock pauses, and play is disabled, once both have stopped.
  - **Numbers.** The first card is the average time from call to destination, what our method minimises, as in the replay. The average wait comes second, and the longest wait is among the small numbers. All count everyone who has called: a passenger who boarded counts the call to boarding, one still on the way counts the call to now. On the default building (21 floors, 6 cars, lunch ×1.5, seed 0) LOOK's average wait is lower for the first half hour (27.3 s against 29.8 s at 33:45), while its time to destination is higher (78.9 s against 66.6 s): the wait alone would rank the methods the wrong way round. Counting only the delivered would favour a method that leaves people waiting once the building is past its capacity. For example, at three times the evening rate on the 12-floor office, LOOK's delivered-only average was lower than ours while it left 434 people waiting against our 276.
  - **Overload.** Past its capacity a building's queue grows without end, and the core's cost per call grows with it: on 21 floors with morning traffic at three times the rate, one 2-second step took 0.3 s at about 460 people waiting and 2.5 s at about 900. So the page stops a building when more than 500 people are waiting, with a banner like the retry guard's; in a comparison the other method runs on. The engine itself is unchanged. An exported session ends at the earliest such stop, where the PC's run and the page's still agree.
  - **Changes.** Profile, rate and seed apply from the moment they change, like any edit. A building or a comparison starts the run over.
  - **Recorded tabs.** The other tabs and every recorded number are unchanged.

## Parity (what "the same" means)
- **Core.** The WASM module gives the reference's car and costs on every golden vector (`gui/tests/core.test.js`).
- **Engine.** `output.csv` and `trace.jsonl` are byte-identical to Python on every recorded scenario and method in `gui/runs/` (29 runs), the golden runs, and every hand-solved and contract-example golden (`gui/tests/engine.test.js`).
- **Random streams.** The integer boarding milliseconds and the generated requests equal Python's for 1,000,000 draws and about 957,000 requests (`gui/tests/gen.test.js`, `gui/tests/fixtures/random.json`, rebuilt and checked on every CI platform by `tests/live/`).
  - The floats themselves are not identical, and this is the guarantee ADR-0009 already gives. Measured on 2026-12-17, JavaScript's `log`, `sin` and `cos` differ from CPython's in the last bit for about 5% of draws.
  - CPython on Windows and on Linux also differ from each other: about 2.9% of `gauss` draws and 0.16% of `expovariate` draws.
  - No difference reaches a millisecond. There were 0 differences in 1,000,000 boarding times and 500,000 arrivals accumulated over about 187 simulated hours, between any two of the three.
- **Sessions.** A scripted session with passengers, two outages (one repaired) and a rate change equals one batch run of its final inputs for both methods. Its committed export replays byte for byte under `elevsim replay` (`gui/tests/live.test.js`, `tests/live/test_replay.py`).
- **Browser.** `scripts/smoke.py` opens the page in headless Chrome three times, with no script error allowed. With a comparison and a car out of service, the run must move. On the 12-floor office at three times the evening rate, the run must stop where the retry guard ends it, with play disabled and Start over offered. The script drives Chrome over the DevTools protocol and reads each page only once its numbers are on screen: a one-shot DOM dump on a slow CI machine could catch the page before the core had loaded.

## Consequences
- The engine's bookkeeping exists twice. A change to `sim/engine.py` must be made in `gui/engine.js` too. The parity tests fail until it is, because the recorded scenarios are regenerated by Python.
- At the default rate the live session costs about 3 ms per frame on the 6-car office with a comparison (95th percentile; a Node test asserts under 16 ms). At the top rate an overloaded baseline can take up to about 0.2 s in one step, just before its retry guard stops it.
- Building the core for the page needs Docker (or a local emsdk). Nothing else changes for Python users.
