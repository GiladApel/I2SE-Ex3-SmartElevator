"""Architecture fitness tests: dependency direction, MicroPython subset, frozen contract.

ADR-0001 (layers), ADR-0003 (core subset), ADR-0015 (contract frozen).
"""

from __future__ import annotations

import ast
import hashlib
import re
from pathlib import Path

import pytest

from tests.helpers import REPO

CORE = REPO / "src" / "elevcore"
CORE_FILES = sorted(CORE.glob("*.py"))

SCHEMA_SHA256 = "dcfcb966a7784300711834fbc1f7e0325eb0684807afea148a925087cea6710e"
CONTRACT_SHA256 = "a192df9dd574933c2a4f8d391a2a308b2bf651c3b3c6c068a1adcb9fa049b032"

FORBIDDEN_CALLS = {"float", "round", "set", "frozenset", "hash", "eval", "exec"}
DICT_VIEWS = {"items", "keys", "values"}


def core_violations(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    out: list[str] = []

    def where(node: ast.AST) -> str:
        return f"{path.name}:{getattr(node, 'lineno', '?')}"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not alias.name.startswith("elevcore"):
                    out.append(f"{where(node)} import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and not (node.module or "").startswith("elevcore"):
                out.append(f"{where(node)} from {node.module} import ...")
        elif isinstance(node, ast.Constant) and isinstance(node.value, float | complex):
            out.append(f"{where(node)} float literal {node.value!r}")
        elif isinstance(node, ast.BinOp | ast.AugAssign) and isinstance(node.op, ast.Div):
            out.append(f"{where(node)} true division '/' (use '//')")
        elif isinstance(node, ast.JoinedStr):
            out.append(f"{where(node)} f-string")
        elif isinstance(node, ast.Set | ast.SetComp):
            out.append(f"{where(node)} set literal (iteration order not portable)")
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in FORBIDDEN_CALLS
        ):
            out.append(f"{where(node)} call to {node.func.id}()")
        if isinstance(node, ast.For | ast.comprehension):
            it = node.iter
            if (
                isinstance(it, ast.Call)
                and isinstance(it.func, ast.Attribute)
                and it.func.attr in DICT_VIEWS
            ):
                out.append(f"{where(it)} iteration over .{it.func.attr}() (dict order)")
        if isinstance(node, ast.FunctionDef):
            for inner in ast.walk(node):
                if (
                    isinstance(inner, ast.Call)
                    and isinstance(inner.func, ast.Name)
                    and inner.func.id == node.name
                ):
                    out.append(f"{where(inner)} recursion in {node.name}()")
    return out


def test_core_exists() -> None:
    assert CORE_FILES, "src/elevcore has no modules"


@pytest.mark.parametrize("path", CORE_FILES, ids=[p.name for p in CORE_FILES])
def test_core_is_micropython_subset(path: Path) -> None:
    assert core_violations(path) == []


def test_checker_catches_forbidden_constructs(tmp_path: Path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text(
        "import math\nfrom typing import Any\nx = 1.5\ny = 3 / 2\nz = f'{x}'\ns = {1, 2}\n"
        "w = round(x)\nfor k in d.items():\n    pass\n"
        "def f(n):\n    return f(n - 1)\n",
        encoding="utf-8",
    )
    found = "\n".join(core_violations(bad))
    for needle in (
        "import math",
        "from typing",
        "float literal",
        "true division",
        "f-string",
        "set literal",
        "round()",
        ".items()",
        "recursion",
    ):
        assert needle in found, needle


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module)
    return mods


def test_dependencies_point_inward() -> None:
    for path in (REPO / "src").rglob("*.py"):
        mods = _imports(path)
        if "elevcore" in path.parts:
            assert not any(m.startswith("elevsim") for m in mods), path
        assert not any(m.startswith(("gui", "firmware")) for m in mods), path


def test_contract_frozen() -> None:
    schema = REPO / "schemas" / "elevator-contract.schema.json"
    contract = REPO / "docs" / "CONTRACT.md"
    assert hashlib.sha256(schema.read_bytes()).hexdigest() == SCHEMA_SHA256
    assert hashlib.sha256(contract.read_bytes()).hexdigest() == CONTRACT_SHA256
    block = re.findall(r"```json\n(.*?)```", contract.read_text(encoding="utf-8"), flags=re.S)[0]
    assert schema.read_text(encoding="utf-8") == block
