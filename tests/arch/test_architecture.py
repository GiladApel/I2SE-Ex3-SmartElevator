"""Architecture fitness tests: core rules, dependency direction, frozen contract.

ADR-0001 (layers), ADR-0003 (C++ core rules), ADR-0015 (contract frozen).
"""

from __future__ import annotations

import ast
import hashlib
import re
from pathlib import Path

import pytest

from tests.helpers import REPO

CORE = REPO / "core"
CORE_SOURCES = sorted([*CORE.glob("include/**/*.hpp"), *CORE.glob("src/*.cpp")])

SCHEMA_SHA256 = "dcfcb966a7784300711834fbc1f7e0325eb0684807afea148a925087cea6710e"
CONTRACT_SHA256 = "a192df9dd574933c2a4f8d391a2a308b2bf651c3b3c6c068a1adcb9fa049b032"

# Each rule: (regex on comment-free source, why it is forbidden in the portable core).
CPP_RULES: list[tuple[str, str]] = [
    (r"\b(float|double)\b", "no floating point: ESP32 floats are single precision"),
    (r"\blong\b", "no `long`: 32-bit on Windows/ESP32, 64-bit on Linux; use int32_t/int64_t"),
    (r"\bunordered_\w+", "no unordered containers: iteration order differs across compilers"),
    (r"std::sort\s*\(", "std::sort is not stable; use std::stable_sort or a total-order key"),
    (r"\b(throw|try|catch)\b", "no exceptions in the core"),
    (r"\b(dynamic_cast|typeid)\b", "no RTTI in the core"),
    (r"\b(rand|srand|time|clock)\s*\(|<chrono>|<random>|<ctime>", "no clock or randomness"),
    (r"<iostream>|<fstream>|<cstdio>|\bprintf\s*\(", "no I/O in the core"),
]


def strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    return re.sub(r'"(\\.|[^"\\])*"', '""', text)


def cpp_violations(path: Path) -> list[str]:
    lines = strip_comments(path.read_text(encoding="utf-8")).splitlines()
    return [
        f"{path.name}:{n}: {why}"
        for n, line in enumerate(lines, start=1)
        for pattern, why in CPP_RULES
        if re.search(pattern, line)
    ]


def test_core_sources_exist() -> None:
    assert CORE_SOURCES, "core/ has no sources"


@pytest.mark.parametrize("path", CORE_SOURCES, ids=[p.name for p in CORE_SOURCES])
def test_core_follows_portable_rules(path: Path) -> None:
    assert cpp_violations(path) == []


def test_lint_catches_forbidden_constructs(tmp_path: Path) -> None:
    bad = tmp_path / "bad.cpp"
    bad.write_text(
        "double x; long y; std::unordered_map<int,int> m; std::sort(a, b);\n"
        "try { throw 1; } catch (...) {}\nint t = time(nullptr);\n#include <iostream>\n"
        '// double in a comment is fine\nconst char* s = "float in a string is fine";\n',
        encoding="utf-8",
    )
    found = "\n".join(cpp_violations(bad))
    for needle in (
        "floating point",
        "`long`",
        "unordered",
        "std::sort",
        "exceptions",
        "clock",
        "I/O",
    ):
        assert needle in found, needle
    assert "bad.cpp:5" not in found and "bad.cpp:6" not in found


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module)
    return mods


def test_algorithm_is_not_duplicated_in_src() -> None:
    assert not (REPO / "src" / "elevcore").exists(), "the core lives in C++ (core/), not in src/"


def test_python_reaches_the_core_only_through_corelib() -> None:
    for path in (REPO / "src").rglob("*.py"):
        mods = _imports(path)
        assert not any(m.startswith("tests") for m in mods), f"{path}: src must not use tests/"
        assert not any(m.startswith(("gui", "firmware")) for m in mods), path
        if path.name != "corelib.py":
            assert "ctypes" not in mods, f"{path}: only elevsim/corelib.py may load the core"


def test_contract_frozen() -> None:
    schema = REPO / "schemas" / "elevator-contract.schema.json"
    contract = REPO / "docs" / "CONTRACT.md"
    assert hashlib.sha256(schema.read_bytes()).hexdigest() == SCHEMA_SHA256
    assert hashlib.sha256(contract.read_bytes()).hexdigest() == CONTRACT_SHA256
    block = re.findall(r"```json\n(.*?)```", contract.read_text(encoding="utf-8"), flags=re.S)[0]
    assert schema.read_text(encoding="utf-8") == block
