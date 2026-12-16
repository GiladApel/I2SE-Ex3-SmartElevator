"""`elevsim explain`: one passenger's journey and the decision table the viewer shows."""

from __future__ import annotations

from pathlib import Path

import pytest

from elevsim.cli import EXIT_BAD_INPUT, EXIT_OK, main
from elevsim.explain import decision_table, format_explain, journey, load_run
from tests.helpers import REPO

LUNCH = REPO / "gui" / "runs" / "office-lunch"
OUTAGE = REPO / "gui" / "runs" / "outage"


def test_table_orders_by_cost_and_names_the_savings() -> None:
    run = load_run(LUNCH)
    t = decision_table(run.decisions["R41"])
    assert [(r.car, r.chosen) for r in t.rows] == [("E1", True), ("E2", False), ("E3", False)]
    assert [r.cost_ms for r in t.rows] == [22834, 38183, 45899]
    assert [r.pickup_in_ms for r in t.rows] == [744, 17293, 23809]
    assert t.first == "E1"
    assert t.saved_ms == 38183 - 22834
    assert not t.tie


def test_ineligible_cars_go_last_with_their_reason() -> None:
    t = decision_table(load_run(OUTAGE).decisions["R17-retry1"])
    assert [(r.car, r.eligible) for r in t.rows] == [("E1", True), ("E3", True), ("E2", False)]
    assert t.rows[-1].reason == "out_of_service"
    assert t.rows[-1].cost_ms is None


def test_journey_follows_a_bounce_to_the_retry() -> None:
    steps = journey(load_run(OUTAGE), "R17")
    assert [(s.kind, s.t_ms, s.car, s.floor) for s in steps] == [
        ("call", 114737, "E2", 0),
        ("pickup", 132721, "E2", 0),
        ("bounce", 154367, "E2", 3),
        ("retry", 154367, "E1", 3),
        ("pickup", 170004, "E1", 3),
        ("dropoff", 182747, "E1", 6),
    ]
    assert steps[2].detail == "outage_evacuated"
    assert steps[3].request_id == "R17-retry1"


def test_a_retry_id_explains_the_whole_passenger() -> None:
    run = load_run(OUTAGE)
    assert journey(run, "R17-retry1") == journey(run, "R17")


def test_format_shows_journey_times_and_every_decision() -> None:
    text = format_explain(load_run(OUTAGE), "R17")
    assert "R17: floor 0 -> 6" in text
    assert "wait 55.267 s, ride 12.743 s, total 68.010 s" in text
    assert text.count("Decision for ") == 2
    assert "out_of_service" in text
    lunch = format_explain(load_run(LUNCH), "R41")
    assert "| * E1 |" in lunch
    assert "saves 15.3 s over the next best" in lunch
    assert "predicted dropoff 322.603 s, actual 323.647 s" in lunch


def test_cli_explain(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert main(["explain", str(LUNCH), "R41"]) == EXIT_OK
    assert "Decision for R41" in capsys.readouterr().out
    assert main(["explain", str(LUNCH), "R9999"]) == EXIT_BAD_INPUT
    assert "R9999" in capsys.readouterr().err
    assert main(["explain", str(tmp_path), "R1"]) == EXIT_BAD_INPUT
