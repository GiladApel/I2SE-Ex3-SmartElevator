# Parity report: `example_uniform_150.csv`, `marginal_cost`

**FAIL**: 150 allocate calls (requests and retries) compared with `local` (chosen car and `costs_ms`).

| Target | Answered | Mismatches | Failures | Round trip (median / max) | Board compute (median / max) |
|---|---|---|---|---|---|
| `local` | 150 | 0 | 0 | 0.032 / 0.17 ms | - |
| `tcp:localhost:4242` | 126 | 0 | timeout 24 | 283.536 / 3573.15 ms | 17575.5 / 23125 us |
