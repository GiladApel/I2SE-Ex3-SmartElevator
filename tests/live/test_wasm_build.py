"""The browser core's build (ADR-0018): one pinned emsdk image, every C ABI function exported."""

from __future__ import annotations

import re

from tests.helpers import REPO


def test_both_build_scripts_pin_the_same_emsdk_image() -> None:
    sh = (REPO / "scripts" / "wasm.sh").read_text("utf-8")
    bat = (REPO / "scripts" / "wasm.bat").read_text("utf-8")
    pins = set(re.findall(r"emscripten/emsdk:(\d+\.\d+\.\d+)", sh + bat))
    assert len(pins) == 1, pins


def test_the_module_exports_every_c_abi_function() -> None:
    header = (REPO / "core" / "capi" / "elevcore_c.h").read_text("utf-8")
    api = set(re.findall(r"ELEVCORE_API [^(]*?\b(elevcore_\w+)\(", header))
    cmake = (REPO / "core" / "CMakeLists.txt").read_text("utf-8")
    block = cmake.split("ELEVCORE_EXPORTS", 1)[1].split(")", 1)[0]
    exports = set(re.findall(r"_(elevcore_\w+)", block))
    assert api and api == exports
