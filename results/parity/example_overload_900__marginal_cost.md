# Parity report: `example_overload_900.csv`, `marginal_cost`

**PASS**: 5343 allocate calls (requests and retries) compared with `local` (chosen car and `costs_ms`).

| Target | Answered | Mismatches | Failures | Round trip (median / max) | Board compute (median / max) |
|---|---|---|---|---|---|
| `local` | 5343 | 0 | 0 | 1.672 / 12.986 ms | - |
| `loopback` | 5343 | 0 | 0 | 1.595 / 12.907 ms | - |
| `host` | 5343 | 0 | 0 | 2.11 / 28.62 ms | 736 / 4996 us |
| `mock` | 5343 | 0 | 0 | 2.245 / 11.657 ms | 1380 / 10039 us |
