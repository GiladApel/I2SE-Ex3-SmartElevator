"""The only door from Python to the C++ core (ADR-0003): its C ABI, loaded with ctypes.

Build the library first: `cmake --preset default && cmake --build --preset default`
(or scripts/build_core). Override the location with ELEVCORE_LIB.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
from collections.abc import Sequence
from functools import cache
from pathlib import Path
from typing import Any

from elevsim import REPO_ROOT

ABI_VERSION = 2
NO_STOP = -1_000_000
BUILD_DIR = REPO_ROOT / "build" / "core"


class CoreLibError(RuntimeError):
    """The C++ core library is missing, stale or incompatible."""


def library_path() -> Path:
    env = os.environ.get("ELEVCORE_LIB")
    if env:
        return Path(env)
    name = {"win32": "elevcore.dll", "darwin": "libelevcore.dylib"}.get(
        sys.platform, "libelevcore.so"
    )
    return BUILD_DIR / name


def host_path() -> Path:
    """The native NDJSON host built next to the library."""
    return library_path().parent / (
        "elevcore_host.exe" if sys.platform == "win32" else "elevcore_host"
    )


class CoreLib:
    def __init__(self, path: Path) -> None:
        if not path.exists():
            raise CoreLibError(f"{path} not found: build the core (scripts/build_core)")
        lib = ctypes.CDLL(str(path))
        lib.elevcore_abi_version.restype = ctypes.c_int32
        if lib.elevcore_abi_version() != ABI_VERSION:
            raise CoreLibError(f"{path}: ABI {lib.elevcore_abi_version()} != {ABI_VERSION}")
        lib.elevcore_core_hash.restype = ctypes.c_char_p
        lib.elevcore_session_new.restype = ctypes.c_void_p
        lib.elevcore_session_free.argtypes = [ctypes.c_void_p]
        lib.elevcore_handle.restype = ctypes.c_int32
        lib.elevcore_handle.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_int32,
            ctypes.c_char_p,
            ctypes.c_int32,
        ]
        lib.elevcore_next_stop_fifo.restype = ctypes.c_int32
        lib.elevcore_next_stop_fifo.argtypes = [
            ctypes.POINTER(ctypes.c_int32),
            ctypes.c_int32,
            ctypes.POINTER(ctypes.c_int32),
            ctypes.c_int32,
        ]
        lib.elevcore_plan_json.restype = ctypes.c_int32
        lib.elevcore_plan_json.argtypes = [
            ctypes.c_char_p,
            ctypes.c_int32,
            ctypes.c_char_p,
            ctypes.c_int32,
        ]
        self._lib = lib
        self._plan_buf = ctypes.create_string_buffer(64 * 1024)
        self.path = path

    def core_hash(self) -> str:
        raw: bytes = self._lib.elevcore_core_hash()
        return raw.decode("ascii")

    def plan(
        self, car: dict[str, Any], snap: list[Any], now_ms: int, extra: list[int] | None = None
    ) -> dict[str, Any]:
        """Plan one car's remaining stops (C ABI `elevcore_plan_json`, PC only)."""
        data = json.dumps({"car": car, "snap": snap, "now_ms": now_ms, "extra": extra}).encode()
        n: int = self._lib.elevcore_plan_json(data, len(data), self._plan_buf, len(self._plan_buf))
        if n < 0:
            self._plan_buf = ctypes.create_string_buffer(-n + 1)
            n = self._lib.elevcore_plan_json(data, len(data), self._plan_buf, len(self._plan_buf))
        result: dict[str, Any] = json.loads(self._plan_buf.raw[:n])
        return result

    def session(self) -> Session:
        return Session(self._lib)

    def next_stop_fifo(self, onboard: Sequence[int], waiting_src: Sequence[int]) -> int | None:
        on = (ctypes.c_int32 * len(onboard))(*onboard)
        wait = (ctypes.c_int32 * len(waiting_src))(*waiting_src)
        floor: int = self._lib.elevcore_next_stop_fifo(on, len(onboard), wait, len(waiting_src))
        return None if floor == NO_STOP else floor


class Session:
    """One protocol session inside the library, i.e. the board's static configuration."""

    def __init__(self, lib: ctypes.CDLL) -> None:
        self._lib = lib
        self._ptr = ctypes.c_void_p(lib.elevcore_session_new())
        self._buf = ctypes.create_string_buffer(64 * 1024)

    def handle_text(self, text: str) -> str:
        data = text.encode("utf-8")
        n: int = self._lib.elevcore_handle(self._ptr, data, len(data), self._buf, len(self._buf))
        if n < 0:
            self._buf = ctypes.create_string_buffer(-n + 1)
            n = self._lib.elevcore_handle(self._ptr, data, len(data), self._buf, len(self._buf))
        return self._buf.raw[:n].decode("utf-8")

    def handle(self, msg: dict[str, Any]) -> dict[str, Any]:
        reply: dict[str, Any] = json.loads(self.handle_text(json.dumps(msg)))
        return reply

    def close(self) -> None:
        if self._ptr:
            self._lib.elevcore_session_free(self._ptr)
            self._ptr = ctypes.c_void_p()

    def __del__(self) -> None:
        self.close()


@cache
def load() -> CoreLib:
    """The core library; refuses a build whose baked source hash no longer matches core/."""
    from elevsim.provenance import core_hash

    lib = CoreLib(library_path())
    if os.environ.get("ELEVCORE_ALLOW_STALE") != "1" and lib.core_hash() != core_hash():
        raise CoreLibError(f"{lib.path} was built from other core sources: rebuild the core")
    return lib
