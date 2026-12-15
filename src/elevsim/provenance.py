"""Hashes that tie a run to its inputs and to the exact core sources."""

from __future__ import annotations

import hashlib
import runpy
from functools import cache
from pathlib import Path

from elevsim import REPO_ROOT

CORE_HASH_TOOL = REPO_ROOT / "core" / "tools" / "core_hash.py"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@cache
def core_hash() -> str:
    """sha256 of the C++ core sources; one definition shared with CMake and PlatformIO."""
    digest: str = runpy.run_path(str(CORE_HASH_TOOL))["core_hash"]()
    return digest
