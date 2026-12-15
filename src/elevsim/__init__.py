"""PC adapters around the shared core: contract I/O, generator, simulator, checker, CLI."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMAS_DIR = REPO_ROOT / "schemas"
