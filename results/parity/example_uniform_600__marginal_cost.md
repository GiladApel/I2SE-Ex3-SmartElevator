# Parity report: `example_uniform_600.csv`, `marginal_cost`

**PASS**: 1862 allocate calls (requests and retries) compared with `local` (chosen car and `costs_ms`).

| Target | Answered | Mismatches | Failures | Round trip (median / max) | Board compute (median / max) |
|---|---|---|---|---|---|
| `local` | 1862 | 0 | 0 | 0.226 / 1.365 ms | - |
| `loopback` | 1862 | 0 | 0 | 0.219 / 0.962 ms | - |
| `host` | 1862 | 0 | 0 | 0.44 / 1.972 ms | 179 / 1008 us |
| `mock` | 1862 | 0 | 0 | 0.731 / 16.535 ms | 393 / 4487 us |
