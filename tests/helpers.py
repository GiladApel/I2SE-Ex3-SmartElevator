from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BUILDINGS = REPO / "configs" / "buildings"
GOLDEN = REPO / "tests" / "golden"
