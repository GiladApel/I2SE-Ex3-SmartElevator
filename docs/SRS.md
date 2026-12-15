# Software Requirements Specification — Smart Elevator Allocation (Ex3)

Labels: [SPEC] assignment text, [CONTRACT] class contract (`docs/CONTRACT.md`), [COURSE] course materials, [DECISION] confirmed by the owner, [ASSUMPTION] ours and open to challenge.

## 1. Problem statement
A multi-story building has a set of elevators. Passengers call with **destination dispatch**: they enter their target floor at the call. The system allocates one elevator to each call **online**, in real time and without knowledge of future calls. It aims to minimize total passenger time, from the call until arrival at the destination [SPEC].

The solution has three parts:
- a PC simulator,
- an allocation method,
- the same method on an ESP32, which the simulator queries over WiFi [SPEC].

## 2. The optimization problem
**Building and cars.**
- Floors are integers; distance is the difference of floor numbers [ASSUMPTION].
- Each car e ∈ E has:
  - a served floor set F_e ⊆ F,
  - an effective capacity c_e (ADR-0007),
  - door times o_e (open) and k_e (close),
  - a boarding-time distribution, normal with mean μ_e and std σ_e, clipped at a minimum [CONTRACT],
  - a trapezoid motion model giving travel time τ_e(d) for a distance of d floors [CONTRACT].

**Requests.** r = (t_r, s_r, d_r), with s_r ≠ d_r, revealed at time t_r [CONTRACT].

**Decision.** At t_r, choose e(r) ∈ E_r = { e ∈ E : s_r ∈ F_e ∧ d_r ∈ F_e }.
- The decision is irrevocable [CONTRACT] and may use only information available at t_r (online).
- The stop order of every car follows a fixed directional-sweep policy π (ADR-0004).

**Passenger time.**
- For a passenger with request chain r → r-retry1 → … → r-retryk (ADR-0008): T = DROPOFF(last) − ASSIGN(r).
- Wait W = T − ride time R.

**Objective.**
- minimize Σ_passengers T.
- We also report mean, p95 and max of T, W and R.

**Constraints.**
1. Onboard count ≤ c_e at all times.
2. Cars stop only on floors in F_e.
3. Motion follows the trapezoid model; a stop costs o_e + Σ boarding/alighting + k_e.
4. A passenger is picked up before being dropped off, by the same car.
5. A moving car can add a stop only before its brake point for that stop (ADR-0004).

**Our policy (greedy, marginal cost).**
- Choose e(r) = argmin_e [ T̂_e(r) + Σ_{p ∈ P_e} (D̂_p^{with r} − D̂_p^{without r}) ], subject to the capacity filter.
- T̂ and D̂ are predicted under π using the mean boarding time.
- Complexity per request is O(M·(N log N + P)). Details in `ALGORITHM.md`.

## 3. Functional requirements
The twelve spec items:
1. Repository
2. Optimization problem
3. High-level design
4. Low-level design
5. Allocation method
6. Simulation-parameters JSON
7. Request list and generator
8. Simulation and GUI
9. Testing strategy
10. Output format
11. ESP32 with WiFi/BLE
12. Conclusion

| ID | Requirement | Spec item |
|---|---|---|
| FR-01 | Public Git repository with README, CI, tagged releases per phase | 1 |
| FR-02 | Formal optimization problem documented (this §2) | 2 |
| FR-03 | High-level component and deployment design for PC and ESP32 (`DESIGN.md`) | 3 |
| FR-04 | Low-level class design with public methods and parameters (`DESIGN.md`) | 4 |
| FR-05 | Allocation method `marginal_cost` with capacity filter; baselines `round_robin`, `nearest_car`, `look_eta`; ablations `selfish`, `no_capacity_filter` | 5 |
| FR-06 | Read and validate the contract `SimulationConfig` exactly (schema + all 8 rules of contract §13); reject extra keys | 6 |
| FR-07 | Read and write `requests.csv` exactly per contract §11 (header, sort order) | 7 |
| FR-08 | Generator: `requests.csv` from the contract JSON plus a traffic profile (up-peak, down-peak, lunch, inter-floor; Poisson) | 7 |
| FR-09 | Discrete-event simulation of all cars per the contract motion and door model and our ADRs 0004/0006 | 8 |
| FR-10 | Simulation writes `output.csv` exactly per contract §12: ASSIGN/PICKUP/DROPOFF rows, retry chains | 10 |
| FR-11 | End-of-run invariant check on every CLI run; non-zero exit on violation | 9 |
| FR-12 | Metrics per run: mean, p95 and max of total/wait/ride; stops; retries; fallbacks (`summary.json`) | 8, 12 |
| FR-13 | Overload and car-outage scenarios (outages in run config only) | 8 |
| FR-14 | Replay GUI: cars, doors, load and allocations over time; play/pause/speed (Phase 1); decision trace per passenger (Phase 2) | 8 |
| FR-15 | Decision trace: every candidate car with ETA, own time, delay to others, cost, filter reason (`trace.jsonl`, `elevsim explain`) | 5, 8 |
| FR-16 | ESP32 runs the same allocation core; PC sends each request over WiFi (TCP, NDJSON) and applies the board's answer | 11 |
| FR-17 | Remote calls time out and fall back to the local core; fallbacks are logged and counted | 11 |
| FR-18 | USB serial transport with the same protocol; mock board; in-process loopback | 11 |
| FR-19 | Parity report: Python reference vs C++ core (PC) vs native host vs mock vs Wokwi vs board; mismatches and round-trip median/max | 11, 9 |
| FR-20 | Paired experiments over seeds and loads with win counts and ablation | 5, 12 |
| FR-21 | Generated results: tables, charts, README results and the 12-item deliverables map from one command | 12, 1 |
| FR-22 | Hand-solved scenario documented and used as a golden test | 5, 9 |
| FR-23 | Capacity and what-if analysis (Phase 3) | 12 |
| FR-24 | Optional: self-contained export of the allocator and results for the class repository | 1 |

## 4. Non-functional requirements

| ID | Requirement | Target | Verified by |
|---|---|---|---|
| NFR-01 | Determinism | Same contract JSON + requests + strategy ⇒ identical `output.csv` bytes on Linux and Windows | Golden byte compare in CI on both OS |
| NFR-02 | Simulator speed | 10,000 requests, 30 floors, 8 cars < 5 s (PC-only) [ASSUMPTION] | Benchmark test |
| NFR-03 | Sweep speed | 1,000 paired runs × 500 requests < 60 s with process parallelism [ASSUMPTION] | Benchmark script |
| NFR-04 | Allocator cost | O(M·(N log N + P)) per request; board P95 compute < 50 ms at benchmark load [ASSUMPTION] | `compute_us` in replies |
| NFR-05 | Link latency | Board P95 round trip < 200 ms over hotspot WiFi; timeout 500 ms [ASSUMPTION] | Parity report |
| NFR-06 | Parity | 100% identical decisions on benchmark scenarios | Parity tests and report |
| NFR-07 | Robustness | No livelock; overload ends within guards; board loss never stops a run | Failure-scenario tests |
| NFR-08 | Code quality | Python: `ruff`, `mypy --strict` clean, coverage ≥ 85% on `src/`. C++: `-Wall -Wextra -Werror`, clang-format, ASan/UBSan clean, coverage ≥ 85% on `core/` | CI |
| NFR-09 | Portability | Windows and Linux; ASCII-only paths; no build step for the GUI | CI matrix |
| NFR-10 | Contract fidelity | Contract files unchanged; all outputs schema-valid; no extra keys | Contract-frozen test, checker |
| NFR-11 | Traceability | Every spec item mapped to files and a command in the README | Generated map |

## 5. User stories

| ID | Story | Acceptance criteria |
|---|---|---|
| US-01 | As a **student**, I generate a realistic request file from a building JSON so I can test any allocator. | `elevsim generate` writes a contract-valid `requests.csv`. Every request is servable (rule 6). The same seed gives the same file. |
| US-02 | As a **student**, I simulate a building with a chosen method and get `output.csv`. | `elevsim simulate` writes a schema-valid `output.csv`. The checker passes. The exit code is 0. |
| US-03 | As a **lecturer**, I see that every run verifies itself. | Every CLI run prints the check result. A broken output exits non-zero with the first violation. |
| US-04 | As a **lecturer**, I see why a passenger got a car. | `elevsim explain <run> <request_id>` prints the candidate table. The GUI shows it when the passenger is selected (Phase 2). |
| US-05 | As a **presenter**, I replay a run visually. | The GUI opens from a file, plays and pauses, changes speed, and shows cars, doors and load. |
| US-06 | As a **presenter**, I run the demo with the ESP32 making the decisions over WiFi. | `elevsim simulate --remote tcp:<host>` completes. The parity report shows 0 mismatches and the round-trip median/max. |
| US-07 | As a **presenter**, the demo survives a dead board. | When the board is unplugged mid-run, the run completes. The summary shows the fallback count and reasons. |
| US-08 | As an **evaluator**, I compare methods fairly. | `elevsim compare` runs paired cells and reports win counts, a sign-test p-value, and mean/p95/max. |
| US-09 | As an **evaluator**, I see that the key idea matters. | The ablation table shows `marginal_cost` against `selfish` on the same cells. |
| US-10 | As an **operator**, I see what happens when a car fails or demand spikes. | Outage and overload scenarios finish. No passenger is lost. Retries and bounces are reported. |
| US-11 | As a **building planner**, I find the sustainable arrival rate and how it moves with design changes (Phase 3). | `docs/CAPACITY.md` shows a capacity curve per profile and a what-if table, both generated by script. |
| US-12 | As a **developer**, I set up, test and demo with one click. | `scripts/setup`, `scripts/test` and `scripts/demo` work on Windows (`.bat`) and Linux (`.sh`). |
