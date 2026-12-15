"""The only door from Python to the C++ core (ADR-0003): its C ABI, loaded with ctypes.

Build the library first: `cmake --preset default && cmake --build --preset default`
(or scripts/build_core). Override the location with ELEVCORE_LIB.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
from functools import cache
from pathlib import Path
from typing import Any

from elevsim import REPO_ROOT

ABI_VERSION = 4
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
        lib.elevcore_car_new.restype = ctypes.c_void_p
        lib.elevcore_car_new.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        lib.elevcore_car_free.argtypes = [ctypes.c_void_p]
        i32p, i64p = ctypes.POINTER(ctypes.c_int32), ctypes.POINTER(ctypes.c_int64)
        lib.elevcore_car_plan.restype = ctypes.c_int32
        lib.elevcore_car_plan.argtypes = [
            ctypes.c_void_p, i64p, i32p, ctypes.c_int32, i32p, ctypes.c_int32, ctypes.c_int64,
            i32p, i64p, ctypes.c_int32, i64p, ctypes.c_int32,
        ]  # fmt: skip
        self._lib = lib
        self.path = path

    def core_hash(self) -> str:
        raw: bytes = self._lib.elevcore_core_hash()
        return raw.decode("ascii")

    def car_planner(self, car: dict[str, Any]) -> CarPlanner:
        return CarPlanner(self._lib, car)

    def plan(
        self, car: dict[str, Any], snap: list[Any], now_ms: int, extra: list[int] | None = None
    ) -> dict[str, Any]:
        """One-off plan (tests); the engine keeps a CarPlanner per car instead."""
        planner = self.car_planner(car)
        try:
            return planner.plan(snap, now_ms, extra)
        finally:
            planner.close()

    def session(self) -> Session:
        return Session(self._lib)


class CarPlanner:
    """A car decoded once inside the library; plans use flat int arrays (no JSON per call)."""

    def __init__(self, lib: ctypes.CDLL, car: dict[str, Any]) -> None:
        self._lib = lib
        data = json.dumps(car).encode()
        self._ptr = ctypes.c_void_p(lib.elevcore_car_new(data, len(data)))
        if not self._ptr:
            raise CoreLibError(f"core rejected car config {car.get('id')!r}")

    def plan(self, snap: list[Any], now_ms: int, extra: list[int] | None = None) -> dict[str, Any]:
        waiting, onboard = snap[6], snap[7]
        n_pax = len(waiting) + len(onboard) + (1 if extra is not None else 0)
        cap_stops = 4 * n_pax + 9
        head = (ctypes.c_int64 * 6)(*snap[:6])
        flat = [f for pair in waiting for f in pair]
        w = (ctypes.c_int32 * len(flat))(*flat)
        o = (ctypes.c_int32 * len(onboard))(*onboard)
        x = (ctypes.c_int32 * 2)(*extra) if extra is not None else None
        stops = (ctypes.c_int64 * (8 * cap_stops))()
        pax = (ctypes.c_int64 * (4 * n_pax))()
        n: int = self._lib.elevcore_car_plan(
            self._ptr, head, w, len(waiting), o, len(onboard), now_ms, x,
            stops, cap_stops, pax, n_pax,
        )  # fmt: skip
        if n < 0:
            return {"status": "bad_input" if n == -1 else "buffer"}
        s, q = stops[: 8 * n], pax[: 4 * n_pax]
        return {
            "status": "ok",
            "stops": [s[8 * k : 8 * k + 8] for k in range(n)],
            "pickup_ms": q[0::4],
            "drop_ms": q[1::4],
            "pickup_stop": q[2::4],
            "drop_stop": q[3::4],
        }

    def close(self) -> None:
        if self._ptr:
            self._lib.elevcore_car_free(self._ptr)
            self._ptr = ctypes.c_void_p()

    def __del__(self) -> None:
        self.close()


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
