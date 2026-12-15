"""End-to-end CLI: generate -> simulate (checker runs inside) -> check -> metrics."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from elevsim.cli import EXIT_BAD_INPUT, EXIT_CHECK_FAILED, EXIT_OK, main
from tests.helpers import BUILDINGS, REPO

CONFIG = str(BUILDINGS / "example.config.json")


def generate(tmp_path: Path, n: int = 50) -> Path:
    req = tmp_path / "requests.csv"
    assert (
        main(
            ["generate", "--config", CONFIG, "--n", str(n), "--duration", "300", "--out", str(req)]
        )
        == EXIT_OK
    )
    return req


def simulate(req: Path, out: Path) -> int:
    return main(["simulate", "--config", CONFIG, "--requests", str(req), "--out", str(out)])


def test_walking_skeleton(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    req = generate(tmp_path)
    assert simulate(req, tmp_path / "run") == EXIT_OK
    assert "check: PASS" in capsys.readouterr().out

    output = tmp_path / "run" / "output.csv"
    assert (
        main(["check", "--config", CONFIG, "--requests", str(req), "--output", str(output)])
        == EXIT_OK
    )
    assert (
        main(["metrics", "--config", CONFIG, "--requests", str(req), "--output", str(output)])
        == EXIT_OK
    )
    metrics = json.loads(capsys.readouterr().out.split("check: PASS")[-1])
    assert metrics["total"]["mean"] > 0
    assert main(["validate", CONFIG, "--requests", str(req), "--output", str(output)]) == EXIT_OK


def test_summary_matches_schema(tmp_path: Path) -> None:
    assert simulate(generate(tmp_path), tmp_path / "run") == EXIT_OK
    summary = json.loads((tmp_path / "run" / "summary.json").read_text("utf-8"))
    schema = json.loads((REPO / "schemas" / "summary.schema.json").read_text("utf-8"))
    Draft202012Validator(schema).validate(summary)
    assert summary["check"]["passed"] is True
    assert summary["counts"]["delivered"] == 50


def test_two_runs_are_byte_identical(tmp_path: Path) -> None:
    req = generate(tmp_path, n=200)
    assert simulate(req, tmp_path / "a") == EXIT_OK
    assert simulate(req, tmp_path / "b") == EXIT_OK
    a = (tmp_path / "a" / "output.csv").read_bytes()
    assert a == (tmp_path / "b" / "output.csv").read_bytes()


def test_check_fails_loudly(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    req = generate(tmp_path, n=5)
    assert simulate(req, tmp_path / "run") == EXIT_OK
    output = tmp_path / "run" / "output.csv"
    lines = output.read_text("utf-8").splitlines(keepends=True)
    output.write_text("".join(line for line in lines if ",PICKUP," not in line), "utf-8")
    code = main(["check", "--config", CONFIG, "--requests", str(req), "--output", str(output)])
    assert code == EXIT_CHECK_FAILED
    assert "check: FAIL" in capsys.readouterr().out


def test_bad_inputs_exit_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text('{"seed": 1}', "utf-8")
    assert main(["validate", str(bad)]) == EXIT_BAD_INPUT
    assert "error: schema" in capsys.readouterr().err
    assert main(["validate", str(tmp_path / "missing.json")]) == EXIT_BAD_INPUT


def test_generate_from_a_traffic_profile(tmp_path: Path) -> None:
    office = str(BUILDINGS / "office_21f_6c.json")
    lunch = str(REPO / "configs" / "traffic" / "lunch.json")
    outs = []
    for load, name in (("1", "a.csv"), ("1", "b.csv"), ("2", "c.csv")):
        out = tmp_path / name
        argv = ["generate", "--config", office, "--traffic", lunch, "--load", load]
        assert main([*argv, "--duration", "300", "--out", str(out)]) == EXIT_OK
        outs.append(out.read_text("utf-8").splitlines())
    a, b, c = outs
    assert a == b
    assert a[0] == "request_id,time_s,src,dst"
    assert 1.5 * len(a) < len(c) < 2.5 * len(a)
    assert all(float(row.split(",")[1]) <= 300 for row in c[1:])
