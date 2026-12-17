"""Read the result files the report is built from (`results/`, `gui/runs/`)."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

PHASE1 = "results/experiments/phase1/comparison.json"
OUTAGE = "results/experiments/outage/comparison.json"
EVAL = "results/experiments/eval/comparison.json"
EVAL_OUTAGE = "results/experiments/eval_outage/comparison.json"
MUTATION_CORE = "results/mutation/core.json"
CAPACITY = "results/capacity/office/capacity.json"
WHATIF = "results/capacity/office/whatif.json"
MUTATION_PYTHON = "results/mutation/python.json"


def load_json(root: Path, rel: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((root / rel).read_text(encoding="utf-8"))
    return data


def parity_files(root: Path) -> list[str]:
    """Parity reports, smallest run first; reports in subfolders (Wokwi, board) come last."""
    base = root / "results" / "parity"
    found = [p for p in base.rglob("*.json") if p.is_file()]

    def key(p: Path) -> tuple[int, int, str]:
        depth = len(p.relative_to(base).parts)
        compared = int(json.loads(p.read_text(encoding="utf-8"))["compared"])
        return depth, compared, p.as_posix()

    return [p.relative_to(root).as_posix() for p in sorted(found, key=key)]


def cell_rows(root: Path, comparison_rel: str) -> list[dict[str, str]]:
    path = (root / comparison_rel).parent / "cells.csv"
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def profile_means(rows: list[dict[str, str]]) -> dict[str, dict[str, float]]:
    """Mean total time per profile and strategy, over the cells where every strategy drained."""
    by_cell: dict[tuple[str, str, str], list[dict[str, str]]] = {}
    for r in rows:
        by_cell.setdefault((r["profile"], r["load"], r["k"]), []).append(r)
    sums: dict[str, dict[str, list[float]]] = {}
    for (profile, _, _), runs in by_cell.items():
        if all(r["drained"] == "true" for r in runs):
            for r in runs:
                sums.setdefault(profile, {}).setdefault(r["strategy"], []).append(
                    float(r["total_mean"])
                )
    return {p: {s: round(sum(v) / len(v), 3) for s, v in per.items()} for p, per in sums.items()}
