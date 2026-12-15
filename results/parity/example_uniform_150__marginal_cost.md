# Parity report: `example_uniform_150.csv`, `marginal_cost`

**PASS**: 150 allocate calls (requests and retries) compared with `local` (chosen car and `costs_ms`).

| Target | Answered | Mismatches | Failures | Round trip (median / max) | Board compute (median / max) |
|---|---|---|---|---|---|
| `local` | 150 | 0 | 0 | 0.039 / 0.293 ms | - |
| `loopback` | 150 | 0 | 0 | 0.034 / 0.12 ms | - |
| `host` | 150 | 0 | 0 | 0.105 / 1.425 ms | 24 / 646 us |
| `mock` | 150 | 0 | 0 | 0.182 / 0.947 ms | 59 / 776 us |
