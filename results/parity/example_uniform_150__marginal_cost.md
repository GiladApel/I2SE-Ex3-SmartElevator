# Parity report: `example_uniform_150.csv`, `marginal_cost`

**PASS**: 150 allocate calls (requests and retries) compared with `local` (chosen car and `costs_ms`).

| Target | Answered | Mismatches | Failures | Round trip (median / max) | Board compute (median / max) |
|---|---|---|---|---|---|
| `local` | 150 | 0 | 0 | 0.041 / 0.126 ms | - |
| `loopback` | 150 | 0 | 0 | 0.032 / 0.053 ms | - |
| `host` | 150 | 0 | 0 | 0.156 / 0.394 ms | 33 / 84 us |
| `mock` | 150 | 0 | 0 | 0.139 / 0.778 ms | 45 / 408 us |
