"""Hashes that tie a run to its inputs and to the exact core sources."""

from __future__ import annotations

import hashlib
from pathlib import Path

CORE_DIR = Path(__file__).resolve().parents[1] / "elevcore"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def core_hash(core_dir: Path = CORE_DIR) -> str:
    """sha256 over the core's .py files (name + bytes, sorted); the board reports the same."""
    h = hashlib.sha256()
    for p in sorted(core_dir.glob("*.py")):
        h.update(p.name.encode("utf-8") + b"\n")
        h.update(p.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()
