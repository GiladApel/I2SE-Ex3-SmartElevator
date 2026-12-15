"""Win counts and the two-sided sign test (ADR-0016)."""

from __future__ import annotations

import pytest

from elevsim.experiments.stats import Score, Tally, better, sign_test, tally


@pytest.mark.parametrize(
    ("wins", "losses", "p"),
    [
        (0, 0, 1.0),
        (1, 0, 1.0),  # 2 * 1/2
        (5, 0, 0.0625),  # 2 * 1/32
        (0, 5, 0.0625),
        (8, 2, 0.109375),  # 2 * (1 + 10 + 45) / 1024
        (10, 0, 0.001953125),  # 2 / 1024
        (3, 3, 1.0),  # 2 * 42/64 > 1, capped
        (60, 20, 8.580559867049611e-06),  # 2 * sum(C(80, i), i <= 20) / 2**80
    ],
)
def test_sign_test_hand_values(wins: int, losses: int, p: float) -> None:
    assert sign_test(wins, losses) == pytest.approx(p, rel=1e-12)


def test_lower_value_wins() -> None:
    assert better(Score(True, 10.0), Score(True, 12.0)) == -1
    assert better(Score(True, 12.0), Score(True, 10.0)) == 1
    assert better(Score(True, 10.0), Score(True, 10.0)) == 0


def test_a_drained_run_beats_one_that_ended_on_a_guard() -> None:
    """An undrained run's metrics cover only the passengers it delivered, so they are not
    comparable: it loses to any drained run, and two undrained runs tie."""
    assert better(Score(True, 500.0), Score(False, 100.0)) == -1
    assert better(Score(False, 100.0), Score(True, 500.0)) == 1
    assert better(Score(False, 100.0), Score(False, 500.0)) == 0


def test_tally() -> None:
    pairs = [
        (Score(True, 1.0), Score(True, 2.0)),
        (Score(True, 1.0), Score(True, 2.0)),
        (Score(True, 3.0), Score(True, 2.0)),
        (Score(True, 2.0), Score(True, 2.0)),
    ]
    t = tally(pairs)
    assert t == Tally(won=2, lost=1, tied=1)
    assert t.n == 4
    assert t.p_value == sign_test(2, 1) == 1.0
