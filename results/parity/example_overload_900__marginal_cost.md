# Parity report: `example_overload_900.csv`, `marginal_cost`

**PASS**: 5343 allocate calls (requests and retries) compared with `local` (chosen car and `costs_ms`).

| Target | Answered | Mismatches | Failures | Round trip (median / max) | Board compute (median / max) |
|---|---|---|---|---|---|
| `local` | 5343 | 0 | 0 | 1.132 / 10.641 ms | - |
| `loopback` | 5343 | 0 | 0 | 1.118 / 5.912 ms | - |
| `host` | 5343 | 0 | 0 | 1.247 / 34.608 ms | 548 / 5227 us |
| `mock` | 5343 | 0 | 0 | 1.429 / 30.689 ms | 897 / 30289 us |
