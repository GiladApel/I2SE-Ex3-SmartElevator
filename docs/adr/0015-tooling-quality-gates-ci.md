# ADR-0015: Tooling, quality gates and CI

- Status: Accepted
- Date: 2026-12-15

## Context
The course toolchain is Python with pytest, ruff, mypy and `pyproject.toml`, plus CI and a Git workflow [COURSE]. CI must run on Linux and Windows [DECISION].

## Decision
- **Packaging:** `pyproject.toml` with hatchling, `requires-python >= 3.12`.
  - Runtime dependency: `jsonschema`.
  - Extras: `dev`; `report` (matplotlib); `hw` (pyserial, mpremote, esptool).
  - Entry point: `elevsim`.
- **Quality gates:**
  - `ruff check` and `ruff format --check`.
  - `mypy --strict`.
  - `pytest` with hypothesis.
  - Coverage ≥ 85% on `src/`, excluding firmware, the serial transport and the GUI.
  - The architecture test (ADR-0001, ADR-0003).
  - A contract-frozen test: the schema file must equal the JSON block in `docs/CONTRACT.md`, with a pinned sha256.
- **pre-commit:** ruff, mypy, check-json, end-of-file-fixer, the contract-frozen check.
- **CI workflows:**
  - `ci.yml` runs on push and PR, on Ubuntu (Python 3.12 and 3.14) and Windows (3.14). It runs lint, types and tests; an end-to-end demo (generate, simulate, check); a byte-for-byte golden-file comparison; and `node --test gui/tests`.
  - `micropython.yml` builds the pinned MicroPython Unix port (cached) and runs the parity tests.
  - `mutation.yml` runs mutmut on `src/elevcore`, on manual trigger and weekly. Linux only, since mutmut has no native Windows support.
  - `pages.yml` is optional, for Phase 3.
- **Git:**
  - Conventional Commits.
  - One branch per card, `feat/cNN-slug`.
  - A PR per card, squash-merged when CI is green.
  - Tags `v0.1.0`, `v0.2.0`, `v0.3.0`, one per phase.
- **One-click scripts:** `scripts/{setup,demo,test,flash}.{bat,sh}`.

## Consequences
- Every merge is linted, typed and tested on both operating systems.
- MicroPython parity is proven on every change to the core.
- The mutation score is evidence that the tests catch real faults.
