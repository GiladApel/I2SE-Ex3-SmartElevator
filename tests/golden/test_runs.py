"""Golden runs (tests/golden/runs.py): the trace and the counters, byte-exact, beside output.csv."""

from __future__ import annotations

import json

import pytest

from tests.golden.runs import CASES, RUNS, files


@pytest.mark.parametrize("case", list(CASES))
def test_golden_run(case: str) -> None:
    for name, text in files(case).items():
        assert text == (RUNS / case / name).read_text(encoding="utf-8"), f"{case}/{name}"


def test_golden_runs_cover_what_output_csv_does_not() -> None:
    counts = {c: json.loads((RUNS / c / "counts.json").read_text("utf-8")) for c in CASES}
    assert counts["example_outage"]["evacuations"] > 0
    assert counts["example_outage"]["retries"] > 0
    assert counts["hand_4x2_crowd"]["bounces"] > 0
    events = {
        json.loads(line).get("event")
        for c in CASES
        for line in (RUNS / c / "trace.jsonl").read_text("utf-8").splitlines()
    }
    assert {"out_of_service", "in_service", "doors_opened", "depart", "arrive"} <= events
