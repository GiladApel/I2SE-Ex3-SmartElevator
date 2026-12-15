"""Canonical hash of the shared core sources (ADR-0003). The one definition used by CMake, the
PlatformIO build and elevsim.provenance, so the board can prove which core it runs.

sha256 over the sorted files core/include/**/*.hpp and core/src/*.cpp: for each file its path
relative to core/ (POSIX), a newline, and its bytes with CRLF normalized to LF.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]


def core_files(core: Path = CORE) -> list[Path]:
    files = [*core.glob("include/**/*.hpp"), *core.glob("src/*.cpp")]
    return sorted(files, key=lambda p: p.relative_to(core).as_posix())


def core_hash(core: Path = CORE) -> str:
    h = hashlib.sha256()
    for p in core_files(core):
        h.update(p.relative_to(core).as_posix().encode("utf-8") + b"\n")
        h.update(p.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


if __name__ == "__main__":
    sys.stdout.write(core_hash(Path(sys.argv[1]) if len(sys.argv) > 1 else CORE))
