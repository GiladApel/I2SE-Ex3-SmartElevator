"""Mutation testing (TESTING §6): the core's mutant generator and the triage list."""

from __future__ import annotations

import json

from tests.helpers import REPO
from tests.mutation.core import Mutant, apply, equivalent_keys, mutants, score

SRC = """#include <vector>
// a < b in a comment
int f(int a, int b) {
    const char* s = "x == y";
    if (a < b && !done(a)) {
        return -a + 1;
    }
    return a >= 0 ? b : 0;
}
"""


def _ops(text: str) -> list[tuple[int, str, str]]:
    return [(m.line, m.before, m.after) for m in mutants("core/src/x.cpp", text)]


def test_mutants_skip_comments_strings_and_preprocessor_lines() -> None:
    ops = _ops(SRC)
    assert all(line not in (1, 2, 4) for line, _, _ in ops)
    assert (5, "<", "<=") in ops and (5, "&&", "||") in ops and (5, "!", "") in ops
    assert (6, "-", "") in ops and (6, "+", "-") in ops and (6, "1", "0") in ops
    assert (8, ">=", ">") in ops and (8, "0", "1") in ops


def test_mutants_leave_templates_pointers_and_arrows_alone() -> None:
    text = "std::vector<int32_t> v;\nconst Car* c = p->next;\nx = a << 2;\n"
    assert _ops(text) == [(3, "2", "3")]


def test_mutants_are_in_source_order_and_apply_one_change() -> None:
    ms = mutants("core/src/x.cpp", SRC)
    assert ms == sorted(ms, key=lambda m: (m.line, m.col, m.after))
    m = next(m for m in ms if m.before == "<" and m.line == 5)
    out = apply(SRC, m)
    assert out.splitlines()[4] == "    if (a <= b && !done(a)) {"
    assert [a for a, b in zip(out.splitlines(), SRC.splitlines(), strict=True) if a != b] == [
        "    if (a <= b && !done(a)) {"
    ]


def test_mutants_keep_line_endings() -> None:
    crlf = SRC.replace("\n", "\r\n")
    m = mutants("core/src/x.cpp", crlf)[0]
    assert apply(crlf, m).count("\r\n") == crlf.count("\r\n")


def test_equivalent_mutants_match_by_source_line_not_by_number() -> None:
    m = Mutant("core/src/x.cpp", 5, 10, "    if (a < b && !done(a)) {", "<", "<=")
    entry = {"file": m.file, "source": "if (a < b && !done(a)) {", "column": 6}
    entry |= {"before": "<", "after": "<=", "reason": "r"}
    assert m.key in equivalent_keys([entry])
    assert Mutant(m.file, 50, 10, m.source, "<", "<=").key == m.key  # moved: still the same
    assert Mutant(m.file, 50, 10, m.source, "<", "<=", 1).key != m.key  # a second copy of the line


def test_repeated_lines_and_operators_get_distinct_keys() -> None:
    text = "x = a || b || c;\nx = a || b || c;\n"
    keys = [m.key for m in mutants("core/src/x.cpp", text) if m.before == "||"]
    assert len(keys) == len(set(keys)) == 4


def test_score_counts_timeouts_as_killed_and_drops_invalid_and_equivalent() -> None:
    s = score({"killed": 6, "timeout": 2, "survived": 2, "invalid": 5, "equivalent": 3})
    assert s == 0.8


def test_equivalent_list_is_well_formed() -> None:
    entries = json.loads((REPO / "tests/mutation/equivalent.json").read_text(encoding="utf-8"))
    keys = equivalent_keys(entries)
    assert len(keys) == len(entries)
    for e in entries:
        assert set(e) - {"occurrence"} == {"file", "source", "column", "before", "after", "reason"}
        assert e["reason"].strip()
        text = (REPO / e["file"]).read_text(encoding="utf-8")
        # every entry names exactly one mutant the generator makes
        matches = [m for m in mutants(e["file"], text) if m.key in equivalent_keys([e])]
        assert len(matches) == 1, e


def test_mutmut_survivors_and_score_are_read_from_its_output() -> None:
    from tests.mutation.python import mutated_files, summarize, survivors

    listing = (
        "    elevsim.check.x_check_run__mutmut_2: survived\n"
        "    elevsim.check.x_check_run__mutmut_3: killed\n"
        "    elevsim.sim.engine.x_go__mutmut_1: no tests\n"
    )
    assert survivors(listing) == [
        "elevsim.check.x_check_run__mutmut_2",
        "elevsim.sim.engine.x_go__mutmut_1",
    ]
    stats = {"total": 12, "killed": 6, "timeout": 1, "segfault": 0, "suspicious": 1}
    stats |= {"survived": 1, "no_tests": 1, "skipped": 2}
    r = summarize(stats, ["a", "b"], mutated_files(), "mutmut 9")
    assert (r["mutants"], r["killed"], r["survived"], r["score"]) == (10, 8, 2, 0.8)
    assert mutated_files() == ["src/elevsim/sim/engine.py", "src/elevsim/check.py"]


def test_only_survivors_missing_from_the_baseline_count_as_new() -> None:
    from tests.mutation.core import new_survivors

    s = {"file": "core/src/x.cpp", "line": 3, "source": "a < b", "before": "<", "after": "<="}
    moved = s | {"line": 9}
    other = s | {"before": "0", "after": "1"}
    assert new_survivors({"survivors": [moved, other]}, {"survivors": [s]}) == [
        "core/src/x.cpp|a < b|0|1"
    ]
