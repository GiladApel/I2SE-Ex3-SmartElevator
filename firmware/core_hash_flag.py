# PlatformIO pre-script: bake the core source hash into the firmware, using the one definition in
# core/tools/core_hash.py, so `hello_ok.core_hash` proves which core the board runs.
import os
import sys

Import("env")  # noqa: F821 - provided by PlatformIO (SCons)

core_dir = os.path.normpath(os.path.join(env.subst("$PROJECT_DIR"), "..", "core"))  # noqa: F821
sys.path.insert(0, os.path.join(core_dir, "tools"))
from pathlib import Path  # noqa: E402

from core_hash import core_hash  # noqa: E402

digest = core_hash(Path(core_dir))
env.Append(CPPDEFINES=[("ELEVCORE_CORE_HASH", f'\\"{digest}\\"')])  # noqa: F821
print("elevcore core_hash:", digest)
