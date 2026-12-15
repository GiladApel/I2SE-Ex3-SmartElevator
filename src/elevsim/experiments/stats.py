"""Win counts and the exact two-sided sign test (ADR-0016)."""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction


@dataclass(frozen=True)
class Score:
    drained: bool
    value: float


def better(a: Score, b: Score) -> int:
    """-1 if a wins, 1 if b wins, 0 for a tie. An undrained run's metrics cover only the
    passengers it delivered, so it loses to any drained run and ties with another undrained one."""
    if a.drained != b.drained:
        return -1 if a.drained else 1
    if not a.drained or a.value == b.value:
        return 0
    return -1 if a.value < b.value else 1


def sign_test(wins: int, losses: int) -> float:
    """Exact two-sided p-value under H0: P(win) = 1/2, ties excluded."""
    n = wins + losses
    tail = sum(math.comb(n, i) for i in range(min(wins, losses) + 1))
    return float(min(Fraction(1), Fraction(2 * tail, 2**n)))


@dataclass(frozen=True)
class Tally:
    won: int
    lost: int
    tied: int

    @property
    def n(self) -> int:
        return self.won + self.lost + self.tied

    @property
    def p_value(self) -> float:
        return sign_test(self.won, self.lost)


def tally(pairs: Iterable[tuple[Score, Score]]) -> Tally:
    outcomes = [better(a, b) for a, b in pairs]
    return Tally(outcomes.count(-1), outcomes.count(1), outcomes.count(0))
