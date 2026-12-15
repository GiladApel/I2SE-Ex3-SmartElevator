# Parity report: `example_uniform_600.csv`, `marginal_cost`

**PASS**: 1862 allocate calls (requests and retries) compared with `local` (chosen car and `costs_ms`).

| Target | Answered | Mismatches | Failures | Round trip (median / max) | Board compute (median / max) |
|---|---|---|---|---|---|
| `local` | 1862 | 0 | 0 | 0.225 / 1.245 ms | - |
| `loopback` | 1862 | 0 | 0 | 0.206 / 1.402 ms | - |
| `host` | 1862 | 0 | 0 | 0.45 / 2.646 ms | 174 / 868 us |
| `mock` | 1862 | 0 | 0 | 1.216 / 10.25 ms | 654 / 4078 us |
