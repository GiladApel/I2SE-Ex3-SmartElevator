"""`elevsim replay` (ADR-0018): the session the browser exports equals the PC engine's run."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from elevsim.cli import EXIT_CHECK_FAILED, EXIT_OK, main
from elevsim.contract import ContractError
from elevsim.live import replay
from tests.helpers import REPO

SESSION = REPO / "gui" / "tests" / "fixtures" / "live-session.json"


def test_the_browser_session_replays_byte_for_byte(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    until, results = replay(SESSION, tmp_path)
    assert until == 300_000
    assert [r.strategy for r in results] == ["marginal_cost", "look_eta"]
    assert all(r.first_difference is None and r.rows > 300 for r in results)
    assert main(["replay", str(SESSION), "--out", str(tmp_path)]) == EXIT_OK
    assert "marginal_cost: same" in capsys.readouterr().out


def test_a_changed_row_is_reported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    obj = json.loads(SESSION.read_text("utf-8"))
    lines = obj["runs"][0]["output_csv"].splitlines()
    lines[5] = lines[5].replace(",E", ",X", 1)
    obj["runs"][0]["output_csv"] = "\n".join(lines) + "\n"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(obj), "utf-8")
    assert main(["replay", str(bad), "--out", str(tmp_path)]) == EXIT_CHECK_FAILED
    assert "differs at output.csv line 6" in capsys.readouterr().out


def test_sessions_are_schema_checked(tmp_path: Path) -> None:
    obj = json.loads(SESSION.read_text("utf-8")) | {"extra": 1}
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(obj), "utf-8")
    with pytest.raises(ContractError):
        replay(bad, tmp_path)
