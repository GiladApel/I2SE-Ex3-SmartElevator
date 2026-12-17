# ADR-0015: Tooling, quality gates and CI

- Status: Accepted
- Date: 2026-12-15

## Context
The course toolchain is Python with pytest, ruff, mypy and `pyproject.toml`, plus CI and a Git workflow [COURSE]. CI must run on Linux and Windows [DECISION].

## Decision
- **Packaging:** `pyproject.toml` with hatchling, `requires-python >= 3.12`.
  - Runtime dependency: `jsonschema`.
  - Extras: `dev`; `report` (matplotlib); `hw` (pyserial, platformio). The C++ core is built with CMake (presets), not by pip.
  - Entry point: `elevsim`.
- **Quality gates:**
  - `ruff check` and `ruff format --check`.
  - `mypy --strict`.
  - `pytest` with hypothesis.
  - Coverage ≥ 85% on `src/`, excluding firmware, the serial transport and the GUI.
  - The architecture test (ADR-0001) and the C++ core rules (ADR-0003): `-Wall -Wextra -Werror` (MSVC `/W4 /WX`), clang-format, doctest via CTest, ASan/UBSan on Linux, gcovr coverage ≥ 85% on `core/`.
  - A contract-frozen test: the schema file must equal the JSON block in `docs/CONTRACT.md`, with a pinned sha256.
- **pre-commit:** ruff, mypy, check-json, end-of-file-fixer, the contract-frozen check.
- **CI workflows:**
  - `ci.yml` runs on push and PR, on Ubuntu (Python 3.12 and 3.14) and Windows (3.14). It runs lint, types and tests; an end-to-end demo (generate, simulate, check); a byte-for-byte golden-file comparison; and `node --test gui/tests`.
  - `core.yml` builds the C++ core with CMake (MSVC on Windows; GCC and Clang with sanitizers on Linux), runs CTest, the golden-vector and differential tests against the Python reference, and `pio run -e esp32dev` (PlatformIO cache).
  - `mutation.yml` runs the source-level mutation runner `tests/mutation/core.py` on the C++ core and mutmut on the Python simulator and checker, on manual trigger and weekly (Linux). Revised in C14: not Mull, whose runner sees only the doctest binary and would leave out the Python-driven differential tests (TESTING §6).
  - `pages.yml` is optional, for Phase 3.
- **Git:**
  - Conventional Commits.
  - One branch per card, `feat/cNN-slug`.
  - A PR per card, squash-merged when CI is green.
  - Tags `v0.1.0`, `v0.2.0`, `v0.3.0`, one per phase.
- **One-click scripts:** `scripts/{setup,demo,test,flash}.{bat,sh}`.

## Consequences
- Every merge is linted, typed and tested on both operating systems.
- PC↔board parity of the core is proven on every change: the same C++ source, golden vectors, differential tests, and a firmware build.
- The mutation score is evidence that the tests catch real faults.
