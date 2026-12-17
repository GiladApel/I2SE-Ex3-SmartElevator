"""`elevsim report`: rebuild every generated file from `results/` and `gui/runs/` (ADR-0016).

Writes the README generated sections, the mutation scores in TESTING §6, docs/CAPACITY.md,
`gui/evidence.json`, `gui/live.json` and the charts. Nothing is simulated here except with
`--scenarios`, which rebuilds the viewer's runs first.
"""

from __future__ import annotations

import json
from pathlib import Path

from elevsim.report import capacity, sections
from elevsim.report.chart import grouped_bars
from elevsim.report.data import CAPACITY, EVAL, EVAL_OUTAGE, OUTAGE, PHASE1, WHATIF, load_json
from elevsim.report.evidence import build_evidence
from elevsim.report.markers import replace_section
from elevsim.report.scenarios import live_data

README = "README.md"
EVIDENCE = "gui/evidence.json"
TESTING = "docs/TESTING.md"
LIVE = "gui/live.json"


def render(root: Path, current_core: str) -> dict[str, str]:
    """Every generated file's new text, keyed by its path relative to `root`."""
    readme = (root / README).read_text(encoding="utf-8")
    for name, body in [
        ("deliverables", sections.deliverables(root)),
        ("main-story", sections.main_story(root, current_core)),
        ("results", sections.results(root, current_core)),
        ("hardware", sections.hardware(root)),
        ("conclusion", sections.conclusion(root)),
    ]:
        readme = replace_section(readme, name, body)
    cap, wi = load_json(root, CAPACITY), load_json(root, WHATIF)
    readme = replace_section(readme, "capacity", capacity.readme(cap, wi))
    title, groups, series, values = sections.chart(root, PHASE1)
    e_title, e_groups, e_series, e_values = sections.chart(root, EVAL)
    testing = replace_section(
        (root / TESTING).read_text(encoding="utf-8"),
        "mutation",
        sections.mutation(root, current_core),
    )
    prop = capacity.proposed(wi)
    doc = (root / capacity.DOC).read_text(encoding="utf-8")
    for name, body in [
        ("capacity-curves", capacity.curves(cap, prop)),
        ("whatif-table", capacity.whatif_table(cap, wi)),
        ("capacity-findings", capacity.findings(cap, wi)),
    ]:
        doc = replace_section(doc, name, body)
    return {
        README: readme,
        TESTING: testing,
        capacity.DOC: doc,
        capacity.CURVES: capacity.chart(cap, prop),
        EVIDENCE: json.dumps(build_evidence(root), indent=1) + "\n",
        LIVE: json.dumps(live_data(root), indent=1) + "\n",
        sections.CHART: grouped_bars(title, groups, series, values, "seconds"),
        sections.EVAL_CHART: grouped_bars(e_title, e_groups, e_series, e_values, "seconds"),
    }


def stale(root: Path, current_core: str) -> list[str]:
    """Experiment results that were computed with another core than the one in `core/`."""
    out = []
    for rel in (PHASE1, OUTAGE, EVAL, EVAL_OUTAGE, CAPACITY, WHATIF):
        data = json.loads((root / rel).read_text(encoding="utf-8"))
        if data["inputs"]["core_hash"] != current_core:
            out.append(rel)
    return out


def write(root: Path, current_core: str, check: bool) -> list[str]:
    """Write what changed (or, with `check`, only list it). Returns the changed paths."""
    changed = []
    for rel, text in render(root, current_core).items():
        path = root / rel
        if path.exists() and path.read_text(encoding="utf-8") == text:
            continue
        changed.append(rel)
        if not check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
    return changed
