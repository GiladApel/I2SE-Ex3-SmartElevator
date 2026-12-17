"""`elevsim report`: marker-bounded sections, existing files only, deterministic, up to date."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from elevsim.cli import EXIT_CHECK_FAILED, EXIT_OK, main
from elevsim.provenance import core_hash
from elevsim.report import EVIDENCE, README, capacity, render, stale, write
from elevsim.report.chart import grouped_bars, line_panels
from elevsim.report.data import parity_files, profile_means
from elevsim.report.evidence import build_evidence
from elevsim.report.markers import begin, end, replace_section
from elevsim.report.scenarios import build_all
from elevsim.report.sections import CHART, DELIVERABLES, deliverables
from tests.helpers import REPO

DOC = f"intro\n{begin('a')}\nold\n{end('a')}\nmiddle\n{begin('b')}\n{end('b')}\ntail\n"


def test_replace_section_changes_only_the_text_between_markers() -> None:
    out = replace_section(DOC, "a", "new\n")
    assert out == DOC.replace("\nold\n", "\nnew\n")
    assert replace_section(out, "a", "new") == out
    assert replace_section(DOC, "b", "x").endswith(f"{begin('b')}\nx\n{end('b')}\ntail\n")


@pytest.mark.parametrize(
    "text",
    [
        "no markers",
        f"{begin('a')}\n{end('a')}\n{begin('a')}\n{end('a')}",
        f"{end('a')}\n{begin('a')}",
    ],
    ids=["missing", "duplicated", "reversed"],
)
def test_replace_section_rejects_bad_markers(text: str) -> None:
    with pytest.raises(ValueError, match="section 'a'"):
        replace_section(text, "a", "x")


def test_deliverables_map_links_only_files_in_git() -> None:
    table = deliverables(REPO)
    links = re.findall(r"\]\(([^)#]+)[^)]*\)", table)
    local = [link for link in links if not link.startswith("https://")]
    assert local
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    for link in local:
        assert any(f == link or f.startswith(link.rstrip("/") + "/") for f in tracked), link
    assert len(table.splitlines()) == 2 + len(DELIVERABLES)


def test_deliverables_map_refuses_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        deliverables(tmp_path)


def test_report_is_deterministic() -> None:
    assert render(REPO, core_hash()) == render(REPO, core_hash())


def test_committed_generated_files_are_up_to_date() -> None:
    """Every number in the README, evidence.json and the chart comes from result files."""
    for rel, text in render(REPO, core_hash()).items():
        assert (REPO / rel).read_text(encoding="utf-8") == text, f"run `elevsim report`: {rel}"


def test_results_were_computed_with_the_current_core() -> None:
    assert stale(REPO, core_hash()) == []
    assert stale(REPO, "0" * 64) != []


def test_evidence_counts_baselines_only_and_skips_the_reference_target() -> None:
    ev = build_evidence(REPO)
    assert {v["strategy"] for v in ev["experiment"]["versus"]} == {
        "look_eta",
        "nearest_car",
        "round_robin",
    }
    assert ev["board"]
    assert all(b["target"] != "local" for b in ev["board"])
    assert [b["source"] for b in ev["board"]] == sorted(
        (b["source"] for b in ev["board"]), key=parity_files(REPO).index
    )


def test_parity_files_put_subfolders_last() -> None:
    files = parity_files(REPO)
    depth = [f.count("/") for f in files]
    assert depth == sorted(depth)


def test_profile_means_use_only_cells_where_every_strategy_drained() -> None:
    def row(k: str, strategy: str, drained: str, mean: str) -> dict[str, str]:
        return {"profile": "lunch", "load": "1.0", "k": k, "strategy": strategy} | {
            "drained": drained,
            "total_mean": mean,
        }

    rows = [
        row("0", "a", "true", "10"),
        row("0", "b", "true", "20"),
        row("1", "a", "true", "30"),
        row("1", "b", "false", "999"),
    ]
    assert profile_means(rows) == {"lunch": {"a": 10.0, "b": 20.0}}


def test_chart_draws_one_bar_per_value_and_caps_the_series() -> None:
    svg = grouped_bars("t", ["g1", "g2"], ["s1", "s2", "s3"], [[1, 2, 3], [4, 5, 6]], "s")
    assert svg.count("<path ") == 6
    assert svg == grouped_bars("t", ["g1", "g2"], ["s1", "s2", "s3"], [[1, 2, 3], [4, 5, 6]], "s")
    with pytest.raises(ValueError, match="at most"):
        grouped_bars("t", ["g"], list("abcde"), [[1, 2, 3, 4, 5]], "s")


def test_scenario_runs_are_byte_reproducible(tmp_path: Path) -> None:
    gui = tmp_path / "gui"
    gui.mkdir()
    shutil.copyfile(REPO / "gui" / "scenarios.json", gui / "scenarios.json")
    (line,) = build_all(REPO, gui, ["small"])
    assert line.startswith("small: 4 run(s)")
    for rel in ["compare.json", "requests.csv", "output.csv", "methods/look_eta/trace.jsonl"]:
        assert (gui / "runs" / "small" / rel).read_bytes() == (
            REPO / "gui" / "runs" / "small" / rel
        ).read_bytes(), rel
    with pytest.raises(ValueError, match="unknown scenario"):
        build_all(REPO, gui, ["nope"])


def _copy_tree_for_report(dst: Path) -> None:
    for rel in [
        README,
        EVIDENCE,
        CHART,
        "docs/TESTING.md",
        capacity.DOC,
        "gui/scenarios.json",
        "results",
        "configs",  # gui/live.json carries the Live tab's buildings and profiles
    ]:
        src = REPO / rel
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst / rel)
        else:
            shutil.copyfile(src, dst / rel)
    for runs in (REPO / "gui" / "runs").iterdir():
        (dst / "gui" / "runs" / runs.name).mkdir(parents=True)
        shutil.copyfile(runs / "compare.json", dst / "gui" / "runs" / runs.name / "compare.json")
    for _, links, _ in DELIVERABLES:
        for _, target in links:
            path = target.split("#")[0]
            if not path or (dst / path).exists():
                continue
            if (REPO / path).is_dir():
                (dst / path).mkdir(parents=True)
            else:
                (dst / path).parent.mkdir(parents=True, exist_ok=True)
                (dst / path).write_text("", encoding="utf-8")


def test_cli_check_fails_on_a_stale_file_and_write_fixes_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _copy_tree_for_report(tmp_path)
    ev = json.loads((tmp_path / EVIDENCE).read_text(encoding="utf-8"))
    ev["experiment"]["cells"] = 1
    (tmp_path / EVIDENCE).write_text(json.dumps(ev), encoding="utf-8")

    assert main(["report", "--check", "--root", str(tmp_path)]) == EXIT_CHECK_FAILED
    assert f"out of date: {EVIDENCE}" in capsys.readouterr().out
    assert main(["report", "--root", str(tmp_path)]) == EXIT_OK
    assert main(["report", "--check", "--root", str(tmp_path)]) == EXIT_OK
    assert "report: up to date" in capsys.readouterr().out
    assert write(tmp_path, core_hash(), check=True) == []


def _row(k: str, s: str, mean: float, drained: str = "true", **kw: str) -> dict[str, str]:
    r = {
        "profile": "lunch", "load": "1.0", "k": k, "strategy": s, "drained": drained,
        "delivered": "10", "stops": "12", "bounces": "0", "total_mean": str(mean),
        "total_p95": str(mean * 2), "total_max": str(mean * 3), "wait_mean": str(mean / 2),
        "wait_p95": str(mean), "ride_mean": str(mean / 2),
    }  # fmt: skip
    return r | kw


def test_wins_matrix_counts_cells_won_against_every_baseline() -> None:
    from elevsim.report import evaluation as ev

    cells = ev.by_cell(
        [
            _row("0", "ours", 10), _row("0", "a", 11), _row("0", "b", 12),
            _row("1", "ours", 10), _row("1", "a", 9), _row("1", "b", 12),
            _row("2", "ours", 10), _row("2", "a", 10), _row("2", "b", 12),
            _row("3", "ours", 50), _row("3", "a", 5, drained="false"), _row("3", "b", 60),
        ]
    )  # fmt: skip
    m = ev.wins_matrix(cells, "ours", ["a", "b"], "total_mean")
    assert m.profiles == ["lunch"] and m.loads == ["1.0"]
    # cell 0 won; cell 1 lost to a; cell 2 tied with a; cell 3 won (a did not drain)
    assert m.wins[("lunch", "1.0")] == (2, 4)
    assert ev.paired(cells) == [("lunch", "1.0", "0"), ("lunch", "1.0", "1"), ("lunch", "1.0", "2")]


def test_tails_average_only_paired_cells_and_count_cost() -> None:
    from elevsim.report import evaluation as ev

    cells = ev.by_cell(
        [
            _row("0", "ours", 10, stops="15", bounces="1"), _row("0", "a", 20),
            _row("1", "ours", 30, stops="5"), _row("1", "a", 40),
            _row("2", "ours", 99), _row("2", "a", 99, drained="false"),
        ]
    )  # fmt: skip
    t = {x.strategy: x for x in ev.tails(cells, ["ours", "a"])}
    assert t["ours"].wait_mean_s == 10.0  # (5 + 15) / 2; cell 2 is not paired
    assert t["ours"].total_max_s == 90.0
    assert t["ours"].stops_per_passenger == 1.0  # 20 stops / 20 delivered
    assert t["ours"].bounces_per_1000 == 50.0
    assert ev.identical(cells, "ours", "a") == 1  # cell 2: same metrics


def test_worst_trip_compares_two_methods_within_one_load_where_both_drained() -> None:
    from elevsim.report import evaluation as ev

    rows = [
        _row("0", "ours", 10), _row("0", "a", 20), _row("0", "b", 1, drained="false"),
        _row("1", "ours", 30), _row("1", "a", 5),
        _row("2", "ours", 99), _row("2", "a", 1, drained="false"),
        {**_row("3", "ours", 500), "load": "2.0"}, {**_row("3", "a", 400), "load": "2.0"},
    ]  # fmt: skip
    cells = ev.by_cell(rows)
    # cell 0 counts although b did not drain; cell 2 does not (a did not); cell 3 is another load
    assert ev.worst_trip(cells, "ours", "a", "1.0") == (90.0, 60.0)


def test_loss_margins_are_the_gap_to_the_best_baseline() -> None:
    from elevsim.report import evaluation as ev

    cells = ev.by_cell(
        [
            _row("0", "ours", 10), _row("0", "a", 11), _row("0", "b", 12),
            _row("1", "ours", 10), _row("1", "a", 9.5), _row("1", "b", 8.75),
            _row("2", "ours", 10), _row("2", "a", 10), _row("2", "b", 12),
        ]
    )  # fmt: skip
    assert ev.loss_margins(cells, "ours", ["a", "b"], "total_mean") == {
        ("lunch", "1.0", "1"): 1.25,
        ("lunch", "1.0", "2"): 0.0,
    }


def test_main_story_and_conclusion_come_from_the_eval_files() -> None:
    from elevsim.report import evaluation as ev
    from elevsim.report import sections
    from elevsim.report.data import EVAL, cell_rows

    story = sections.main_story(REPO, core_hash())
    assert "cells where ours beat every baseline" in story.lower()
    assert sections.EVAL_CHART in story
    text = sections.conclusion(REPO)
    assert "**Waiting plus riding.**" in text and "**Limits.**" in text
    assert "**A car out of service.**" in text
    cells = ev.by_cell(cell_rows(REPO, EVAL))
    top = max({k[1] for k in cells}, key=float)
    mine, other = ev.worst_trip(cells, "marginal_cost", "no_capacity_filter", top)
    filter_line = next(x for x in text.splitlines() if "capacity filter is insurance" in x)
    assert f"{mine:.0f} s against {other:.0f} s" in filter_line
    assert re.search(r"by \d+\.\d( and \d+\.\d)? s", text), "losses carry their margin"


def test_results_fold_the_v010_snapshot() -> None:
    from elevsim.report import sections

    text = sections.results(REPO, core_hash())
    assert text.startswith("<details>") and "</details>" in text
    assert text.index("</details>") < text.index("### Viewer scenarios")


def test_mutation_section_reads_both_result_files(tmp_path: Path) -> None:
    from elevsim.report import sections

    core = {
        "core_hash": "a" * 64, "files": ["core/src/route.cpp"], "mutants": 10, "killed": 6,
        "timeout": 1, "survived": 1, "invalid": 1, "equivalent": 1,
        "killed_by": {"doctest": 5, "pytest": 2}, "score": 0.875,
        "survivors": [{"file": "core/src/route.cpp", "line": 7, "source": "x < y",
                       "before": "<", "after": "<="}],
    }  # fmt: skip
    py = {
        "tool": "mutmut 3.10.0", "files": ["src/elevsim/check.py"], "mutants": 20, "killed": 19,
        "survived": 1, "equivalent_lines": 2, "score": 0.95,
        "survivors": ["elevsim.check.x_f__mutmut_1"],
    }  # fmt: skip
    (tmp_path / "results" / "mutation").mkdir(parents=True)
    (tmp_path / "results/mutation/core.json").write_text(json.dumps(core), "utf-8")
    (tmp_path / "results/mutation/python.json").write_text(json.dumps(py), "utf-8")
    text = sections.mutation(tmp_path, "b" * 64)
    assert "| 10 | 7 | 1 | 1 | 87.5% |" in text
    assert "| 20 | 19 | 1 | 2 lines | 95.0% |" in text
    assert "an older core" in text and "`core/src/route.cpp:7` `<` → `<=`: `x < y`" in text
    assert "elevsim.check.x_f__mutmut_1" in text


def _search(profile: str, strategy: str, cpm: float) -> dict[str, object]:
    probe = {"calls_per_min": cpm / 2, "total_mean_s": 60.0, "sustainable": True}
    over = {"calls_per_min": cpm * 1.5, "total_mean_s": 400.0, "sustainable": False}
    near = {"calls_per_min": cpm * 0.99, "total_mean_s": 150.0, "sustainable": True}
    return {
        "profile": profile,
        "strategy": strategy,
        "calls_per_min": cpm,
        "probes": [probe, near, over],
    }


CAP = {
    "inputs": {"building": "b.json", "core_hash": "ab" * 32},
    "criterion": {"seeds": 5, "tolerance": 0.02},
    "results": [
        _search("up_peak", "marginal_cost", 40.0),
        _search("up_peak", "look_eta", 30.0),
        _search("up_peak", "round_robin", 32.0),
        _search("lunch", "marginal_cost", 50.0),
        _search("lunch", "look_eta", 45.0),
        _search("lunch", "round_robin", 20.0),
    ],
}


def _variant(vid: str, up: float, lunch: float) -> dict[str, object]:
    return {
        "id": vid,
        "change": f"Change {vid}",
        "results": [
            _search("up_peak", "marginal_cost", up),
            _search("lunch", "marginal_cost", lunch),
        ],
    }


WHATIF = {
    "strategy": "marginal_cost",
    "inputs": {"core_hash": "cd" * 32},
    "variants": [
        _variant("plus_car", 48.0, 55.0),  # +20%, +10%
        _variant("express", 44.0, 55.5),  # below plus_car in up-peak, the same in lunch
        _variant("speed", 41.0, 51.0),  # +2.5%, +2%
        _variant("capacity", 44.0, 50.0),
        _variant("minus_car", 34.0, 46.0),  # still above 32 in up-peak, not 45 -> 46 in lunch
    ],
}


def test_capacity_table_bolds_the_best_and_compares_ours_with_the_best_baseline() -> None:
    text = capacity.curves(CAP, "marginal_cost")
    assert "| Up-peak | **40.0** | 30.0 | 32.0 | +25% (Round robin) |" in text
    assert "| Lunch | **50.0** | 45.0 | 20.0 | +11% (First arrival (LOOK)) |" in text
    assert "](img/capacity-curves.svg)" in text and "`abababababab`" in text


def test_whatif_table_shows_each_variant_against_the_baseline() -> None:
    text = capacity.whatif_table(CAP, WHATIF)
    assert "| _baseline_ | 6 cars, as in §3 | 40.0 | 50.0 |" in text
    assert "| `plus_car` | Change plus_car | 48.0 (+20%) | 55.0 (+10%) |" in text
    assert "| `minus_car` | Change minus_car | 34.0 (-15%) | 46.0 (-8%) |" in text
    assert "under ±4%" in text


def test_capacity_findings_are_chosen_by_the_numbers() -> None:
    lines = capacity.findings(CAP, WHATIF).splitlines()
    assert lines[0] == (
        "- **The method.** `marginal_cost` sustains 11–25% more traffic than the best "  # noqa: RUF001
        "baseline, ahead in 2 of 2 profiles (§3)."
    )
    assert lines[1] == (
        "- **The largest gain** is change plus_car: +10% to +20%. "
        "The smallest is change speed: +2% (within the resolution)."
    )
    assert "gains more over the best baseline (+18%) than a seventh car gains" in lines[2]
    assert lines[3] == (
        "- **Express or ordinary.** An express car adds less than an ordinary one in up-peak; "
        "about the same in lunch."
    )
    assert lines[4] == (
        "- **Speed or size.** Speed +25% adds less than capacity +25% in up-peak; "
        "about the same in lunch."
    )
    assert lines[5] == (
        "- **One car out of service** lowers the limit by 8–15%. With five cars, `marginal_cost` "  # noqa: RUF001
        "sustains more than the best baseline with six in up-peak; about the same in lunch."
    )


def test_line_panels_draw_each_series_and_label_ours() -> None:
    svg = capacity.chart(CAP, "marginal_cost")
    assert svg.count("<polyline ") == 6  # 2 profiles x 3 methods
    assert svg.count("<circle ") == 12  # unsustainable probes are left out
    assert ">λ* 40.0</text>" in svg and ">λ* 50.0</text>" in svg
    assert svg == capacity.chart(CAP, "marginal_cost")
    with pytest.raises(ValueError, match="at most"):
        line_panels("t", [("p", [[(1.0, 1.0)]] * 5, "")], list("abcde"), "x", "y")


def test_capacity_readme_gives_each_variants_change_from_ours() -> None:
    text = capacity.readme(CAP, WHATIF)
    assert "| Up-peak | 40.0 | 32.0 (Round robin) | +20% | +10% | +2% | +10% | -15% |" in text
    assert "[CAPACITY.md](docs/CAPACITY.md)" in text and "- **The method.**" in text
