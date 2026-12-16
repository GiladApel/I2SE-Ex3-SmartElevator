"""`gui/evidence.json`: the viewer's win counts and board parity, copied from result files."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from elevsim.report.data import PHASE1, load_json, parity_files


def build_evidence(root: Path) -> dict[str, Any]:
    c = load_json(root, PHASE1)
    versus = [
        {k: v[k] for k in ("strategy", "won", "lost", "tied", "p_value")}
        for v in c["versus"]
        if v["metric"] == "total_mean" and v["scope"] == "all" and not v["ablation"]
    ]
    board = []
    for rel in parity_files(root):
        p = load_json(root, rel)
        for t in p["targets"]:
            if t["target"] == p["baseline"]:
                continue
            board.append(
                {
                    "source": rel,
                    "target": t["target"],
                    "compared": p["compared"],
                    "answered": t["answered"],
                    "mismatches": t["mismatches"],
                    "rtt_ms": t["rtt_ms"],
                    "compute_us": t["compute_us"],
                }
            )
    return {
        "evidence_version": 1,
        "experiment": {
            "source": PHASE1,
            "name": c["experiment"],
            "cells": c["cells"],
            "proposed": c["proposed"],
            "versus": versus,
        },
        "board": board,
    }
