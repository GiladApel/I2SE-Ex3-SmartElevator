# ADR-0006: Stop sequence: doors, alight then board, boarding window, full car

- Status: Accepted
- Date: 2026-12-15

## Context
The contract defines PICKUP and DROPOFF as the moment the doors finished opening. It defines a per-passenger boarding time that is also used for leaving. It does not define the order inside a stop or what a full car does.

## Decision
1. **Sequence.** The car arrives and the doors open (`door_open_s`). At the instant they are open:
   - Passengers whose `dst` is this floor alight and get a DROPOFF row.
   - Then waiting passengers whose direction matches the departure direction (ADR-0004) board in assignment order while there is room, each with a PICKUP row.
   - Passengers who do not fit bounce (ADR-0008).
2. **Dwell** is the sum of the per-passenger times (ADR-0009) of everyone alighting and boarding, one after another. Then the doors close (`door_close_s`) and the car may move.
3. **Boarding window.** While the doors are open (dwell), a newly assigned passenger at this floor whose direction matches boards at once if there is room. Their PICKUP is their call time, and their boarding time extends the dwell.
4. **No reopen.** Once the doors start closing the stop is over. A passenger assigned during closing is served by a new stop: zero travel, then the doors open again.
5. **A full car still stops** and opens at a floor where it has an assigned pickup, even if nobody alights. The contract says the passenger sees the car "arrive full". The trace records such a stop. In `output.csv` it is invisible if nobody boarded or alighted.
   - **Exception (found in C4):** a full car with closed doors does not *reopen on its own floor* just for waiting passengers. Without this rule, a bounced passenger reassigned to the same car makes it reopen, bounce them again and loop every few seconds. They are served on the car's next visit instead.
6. **Idle start.** An idle car (doors closed) assigned a passenger on its own floor opens its doors at once. PICKUP = call time + `door_open_s`, as in the contract example.

## Consequences
- Every PICKUP/DROPOFF time is an event time; none is estimated.
- Alighting first frees room before boarding.
- There is no load-weighing bypass, so in overload a retry costs a stop. This is a noted trade-off.
