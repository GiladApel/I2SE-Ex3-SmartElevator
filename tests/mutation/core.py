"""Source-level mutation testing of the C++ core (TESTING §6, card C14).

Each mutant changes one operator or constant in `core/src`. A worker rebuilds the core in its own
copy, then runs the doctest suite and, if every doctest still passes, the Python suites that reach
the core (goldens, differential tests against tests/reference, engine, failures, end to end). A
mutant is killed when a test fails, survives when all pass, and is invalid when it does not
compile. Run: `python -m tests.mutation.core [--jobs N] [--files core/src/route.cpp ...]`.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tests.helpers import REPO

OUT = REPO / "results" / "mutation" / "core.json"
EQUIVALENT = REPO / "tests" / "mutation" / "equivalent.json"
WORK = REPO / "build" / "mutation"

# (pattern, replacement) per operator. Binary operators are matched with a space on each side,
# which clang-format guarantees and which template brackets, pointers and `->` never have.
SWAPS = {"<": "<=", "<=": "<", ">": ">=", ">=": ">", "==": "!=", "!=": "==", "&&": "||"}
SWAPS |= {"||": "&&", "+": "-", "-": "+", "+=": "-=", "-=": "+="}
BINARY = re.compile(r"(?<= )(<=|>=|==|!=|&&|\|\||\+=|-=|<|>|\+|-)(?= )")
UNARY_MINUS = re.compile(r"(?<=[(\s,=?:])-(?=[A-Za-z_(])")
NOT = re.compile(r"!(?!=)")
LITERAL = re.compile(r"(?<![\w.])\d+(?![\w.])")
BOOL = re.compile(r"\b(true|false)\b")

# The Python suites that reach the core, the fast differential ones first (pytest -x).
PYTEST = [
    "tests/golden",
    "tests/parity",
    "tests/unit/test_engine.py",
    "tests/unit/test_protocol.py",
    "tests/integration/test_failures.py",
    "tests/integration/test_remote_parity.py",
]


@dataclass(frozen=True, order=True)
class Mutant:
    file: str
    line: int
    col: int
    source: str
    before: str
    after: str
    occurrence: int = 0  # earlier lines of the file with the same text

    @property
    def key(self) -> str:
        """Stable while the line is unchanged, whatever its number; names this one mutant."""
        column = self.col - (len(self.source) - len(self.source.lstrip()))
        return _key(self.file, self.source, self.occurrence, column, self.before, self.after)


def _key(file: str, source: str, occurrence: int, column: int, before: str, after: str) -> str:
    return f"{file}|{source.strip()}|{occurrence}|{column}|{before}|{after}"


def _code(line: str) -> str:
    """The line with comments and string or char literals blanked, so columns still match."""
    out: list[str] = []
    quote, i = "", 0
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == "\\":
                out += "  "
                i += 2
                continue
            out.append(" " if ch != quote else ch)
            quote = "" if ch == quote else quote
        elif ch in "\"'":
            out.append(ch)
            quote = ch
        elif line.startswith("//", i):
            break
        else:
            out.append(ch)
        i += 1
    return "".join(out).ljust(len(line))


def mutants(rel: str, text: str) -> list[Mutant]:
    out = []
    seen: dict[str, int] = {}
    for n, raw in enumerate(text.splitlines(), start=1):
        occurrence = seen.get(raw.strip(), 0)
        seen[raw.strip()] = occurrence + 1
        if raw.lstrip().startswith("#"):
            continue
        code = _code(raw)
        found = [(m.start(), m.group(), SWAPS[m.group()]) for m in BINARY.finditer(code)]
        found += [(m.start(), "-", "") for m in UNARY_MINUS.finditer(code)]
        found += [(m.start(), "!", "") for m in NOT.finditer(code)]
        found += [
            (m.start(), m.group(), {"0": "1", "1": "0"}.get(m.group(), str(int(m.group()) + 1)))
            for m in LITERAL.finditer(code)
        ]
        found += [
            (m.start(), m.group(), "false" if m.group() == "true" else "true")
            for m in BOOL.finditer(code)
        ]
        out += [Mutant(rel, n, col, raw, b, a, occurrence) for col, b, a in found]
    return sorted(out, key=lambda m: (m.line, m.col, m.after))


def apply(text: str, m: Mutant) -> str:
    lines = text.splitlines(keepends=True)
    raw = lines[m.line - 1]
    assert raw[m.col : m.col + len(m.before)] == m.before, m
    lines[m.line - 1] = raw[: m.col] + m.after + raw[m.col + len(m.before) :]
    return "".join(lines)


def equivalent_keys(entries: list[dict[str, Any]]) -> set[str]:
    return {
        _key(e["file"], e["source"], e.get("occurrence", 0), e["column"], e["before"], e["after"])
        for e in entries
    }


def new_survivors(report: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """Survivors of this run that the committed run did not have (line numbers ignored)."""

    def keys(r: dict[str, Any]) -> list[str]:
        return [f"{s['file']}|{s['source']}|{s['before']}|{s['after']}" for s in r["survivors"]]

    old = keys(baseline)
    return [k for k in keys(report) if k not in old]


def score(counts: dict[str, int]) -> float:
    """Killed (timeouts included) over the mutants that compiled and are not equivalent."""
    killed = counts["killed"] + counts["timeout"]
    return round(killed / (killed + counts["survived"]), 4)


# ---- runner ---------------------------------------------------------------------------------


@dataclass
class Worker:
    root: Path

    @property
    def build(self) -> Path:
        return self.root / "build"

    def lib(self) -> Path:
        name = {"win32": "elevcore.dll", "darwin": "libelevcore.dylib"}.get(
            sys.platform, "libelevcore.so"
        )
        return self.build / "core" / name

    def doctest(self) -> Path:
        return (
            self.build
            / "core"
            / ("elevcore_tests.exe" if sys.platform == "win32" else "elevcore_tests")
        )


def _run(cmd: list[str], timeout: float, env: dict[str, str] | None = None) -> int | None:
    """Exit code, or None on timeout."""
    try:
        return subprocess.run(
            cmd, cwd=REPO, env=env, timeout=timeout, capture_output=True, check=False
        ).returncode
    except subprocess.TimeoutExpired:
        return None


def _setup(w: Worker, core_hash: str) -> None:
    if w.root.exists():
        shutil.rmtree(w.root)
    (w.root / "src").mkdir(parents=True)
    shutil.copy2(REPO / "CMakeLists.txt", w.root / "src" / "CMakeLists.txt")
    shutil.copytree(
        REPO / "core", w.root / "src" / "core", ignore=shutil.ignore_patterns("__pycache__")
    )
    deps = REPO / "build" / "_deps"
    cmd = [
        "cmake", "-S", str(w.root / "src"), "-B", str(w.build), "-G", "Ninja",
        "-DCMAKE_BUILD_TYPE=RelWithDebInfo",
        f"-DELEVCORE_CORE_HASH_OVERRIDE={core_hash}",
        f"-DFETCHCONTENT_SOURCE_DIR_ARDUINOJSON={deps / 'arduinojson-src'}",
        f"-DFETCHCONTENT_SOURCE_DIR_DOCTEST={deps / 'doctest-src'}",
    ]  # fmt: skip
    subprocess.run(cmd, check=True, capture_output=True)
    subprocess.run(["cmake", "--build", str(w.build)], check=True, capture_output=True)


def _env(w: Worker) -> dict[str, str]:
    return os.environ | {"ELEVCORE_LIB": str(w.lib()), "HYPOTHESIS_PROFILE": "mutation"}


def _write(path: Path, text: str) -> None:
    """Windows may hold a just-built source open for a moment (indexer, antivirus)."""
    for attempt in range(20):
        try:
            path.write_text(text, encoding="utf-8", newline="")
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.5)


def _pytest(w: Worker, timeout: float) -> int | None:
    cmd = [sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", *PYTEST]
    return _run(cmd, timeout, _env(w))


def _test(w: Worker, m: Mutant, limits: tuple[float, float]) -> tuple[str, str]:
    """(outcome, stage): killed/survived/timeout/invalid, and which suite decided it."""
    target = w.root / "src" / m.file
    original = target.read_text(encoding="utf-8")
    _write(target, apply(original, m))
    try:
        if _run(["cmake", "--build", str(w.build)], 600) != 0:
            return "invalid", "build"
        code = _run([str(w.doctest())], limits[0])
        if code is None:
            return "timeout", "doctest"
        if code != 0:
            return "killed", "doctest"
        code = _pytest(w, limits[1])
        if code is None:
            return "timeout", "pytest"
        return ("killed" if code != 0 else "survived"), "pytest"
    finally:
        _write(target, original)


def run(files: list[str], jobs: int, out: Path) -> dict[str, Any]:
    from elevsim.provenance import core_hash

    current = core_hash()
    all_mutants = [m for f in files for m in mutants(f, (REPO / f).read_text(encoding="utf-8"))]
    equivalent = equivalent_keys(json.loads(EQUIVALENT.read_text(encoding="utf-8")))
    workers = [Worker(WORK / f"w{i}") for i in range(jobs)]
    with ThreadPoolExecutor(jobs) as pool:
        list(pool.map(lambda w: _setup(w, current), workers))

    t0 = time.monotonic()
    if _run([str(workers[0].doctest())], 120) != 0:
        raise SystemExit("baseline doctest fails: fix the core first")
    t1 = time.monotonic()
    if _pytest(workers[0], 1800) != 0:
        raise SystemExit("baseline pytest fails: fix the suite first")
    t2 = time.monotonic()
    limits = (max(30.0, 10 * (t1 - t0)), max(120.0, 3 * (t2 - t1)))
    print(f"{len(all_mutants)} mutants, {jobs} workers, limits {limits[0]:.0f}/{limits[1]:.0f} s")

    free: queue.Queue[Worker] = queue.Queue()
    for w in workers:
        free.put(w)

    def one(m: Mutant) -> tuple[Mutant, str, str]:
        w = free.get()
        try:
            return (m, *_test(w, m, limits))
        finally:
            free.put(w)

    results = []
    with ThreadPoolExecutor(jobs) as pool:
        for i, r in enumerate(pool.map(one, all_mutants), start=1):
            results.append(r)
            if r[1] == "survived":
                print(
                    f"[{i}/{len(all_mutants)}] survived {r[0].file}:{r[0].line} "
                    f"{r[0].before!r} -> {r[0].after!r}: {r[0].source.strip()}",
                    flush=True,
                )

    counts = {"killed": 0, "timeout": 0, "survived": 0, "invalid": 0, "equivalent": 0}
    stages = {"doctest": 0, "pytest": 0}
    survivors = []
    for m, outcome, stage in results:
        if outcome == "survived" and m.key in equivalent:
            outcome = "equivalent"
        counts[outcome] += 1
        if outcome in ("killed", "timeout"):
            stages[stage] += 1
        if outcome == "survived":
            survivors.append(
                {"file": m.file, "line": m.line, "source": m.source.strip(), "before": m.before,
                 "after": m.after}
            )  # fmt: skip
    report = {
        "tool": "tests/mutation/core.py",
        "core_hash": current,
        "files": files,
        "mutants": len(results),
        **counts,
        "killed_by": stages,
        "score": score(counts),
        "survivors": survivors,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--files", nargs="*", default=None)
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--baseline", type=Path, help="exit 1 on a survivor this file does not list")
    a = ap.parse_args(argv)
    files = a.files or sorted(
        p.relative_to(REPO).as_posix() for p in (REPO / "core" / "src").glob("*.cpp")
    )
    r = run(files, a.jobs, a.out)
    print(
        f"score {r['score']:.1%}: {r['killed'] + r['timeout']} killed, {r['survived']} survived, "
        f"{r['equivalent']} equivalent, {r['invalid']} invalid"
    )
    if a.baseline:
        new = new_survivors(r, json.loads(a.baseline.read_text(encoding="utf-8")))
        for s in new:
            print(f"new survivor: {s}")
        return 1 if new else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
