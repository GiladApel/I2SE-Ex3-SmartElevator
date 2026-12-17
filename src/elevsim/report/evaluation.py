"""C13 tables from an experiment's cells.csv: per-cell wins against every baseline, tail metrics
and the cost side (stops, bounces). Scoring follows ADR-0016 (`experiments.stats.better`)."""

from __future__ import annotations

from dataclasses import dataclass

from elevsim.experiments.stats import Score, better, sign_test

Key = tuple[str, str, str]  # profile, load, k


def by_cell(rows: list[dict[str, str]]) -> dict[Key, dict[str, dict[str, str]]]:
    out: dict[Key, dict[str, dict[str, str]]] = {}
    for r in rows:
        out.setdefault((r["profile"], r["load"], r["k"]), {})[r["strategy"]] = r
    return out


def score(row: dict[str, str], metric: str) -> Score:
    return Score(row["drained"] == "true", float(row[metric]))


def wins_all(
    cell: dict[str, dict[str, str]], proposed: str, others: list[str], metric: str
) -> bool:
    """The proposed strategy beats every one of `others` in this cell."""
    mine = score(cell[proposed], metric)
    return all(better(mine, score(cell[o], metric)) == -1 for o in others)


@dataclass(frozen=True)
class Matrix:
    profiles: list[str]
    loads: list[str]
    wins: dict[tuple[str, str], tuple[int, int]]  # (profile, load) -> (cells won, cells)


def wins_matrix(
    cells: dict[Key, dict[str, dict[str, str]]], proposed: str, others: list[str], metric: str
) -> Matrix:
    profiles = list(dict.fromkeys(k[0] for k in cells))
    loads = list(dict.fromkeys(k[1] for k in cells))
    wins: dict[tuple[str, str], tuple[int, int]] = {}
    for key, cell in cells.items():
        won, n = wins.get((key[0], key[1]), (0, 0))
        wins[(key[0], key[1])] = (won + wins_all(cell, proposed, others, metric), n + 1)
    return Matrix(profiles, loads, wins)


@dataclass(frozen=True)
class Tail:
    strategy: str
    wait_mean_s: float
    wait_p95_s: float
    ride_mean_s: float
    total_max_s: float
    stops_per_passenger: float
    bounces_per_1000: float


def paired(cells: dict[Key, dict[str, dict[str, str]]]) -> list[Key]:
    """Cells where every strategy drained: the only ones averages may use (ADR-0016)."""
    return [k for k, c in cells.items() if all(r["drained"] == "true" for r in c.values())]


def tails(cells: dict[Key, dict[str, dict[str, str]]], strategies: list[str]) -> list[Tail]:
    keys = paired(cells)
    out = []
    for s in strategies:
        rows = [cells[k][s] for k in keys]
        delivered = sum(int(r["delivered"]) for r in rows)

        def avg(col: str, rows: list[dict[str, str]] = rows) -> float:
            return round(sum(float(r[col]) for r in rows) / len(rows), 3)

        out.append(
            Tail(
                strategy=s,
                wait_mean_s=avg("wait_mean"),
                wait_p95_s=avg("wait_p95"),
                ride_mean_s=avg("ride_mean"),
                total_max_s=max(float(r["total_max"]) for r in rows),
                stops_per_passenger=round(sum(int(r["stops"]) for r in rows) / delivered, 3),
                bounces_per_1000=round(1000 * sum(int(r["bounces"]) for r in rows) / delivered, 2),
            )
        )
    return out


def identical(cells: dict[Key, dict[str, dict[str, str]]], a: str, b: str) -> int:
    """Cells where two strategies produced the same metrics (the same decisions, in practice)."""
    cols = ("delivered", "stops", "total_mean", "total_p95", "total_max", "wait_mean")
    return sum(all(c[a][x] == c[b][x] for x in cols) for c in cells.values())


def worst_trip(
    cells: dict[Key, dict[str, dict[str, str]]], a: str, b: str, load: str
) -> tuple[float, float]:
    """The longest single trip of a and of b at one load, over the cells where both drained."""
    rows = [
        (c[a], c[b])
        for k, c in cells.items()
        if k[1] == load and c[a]["drained"] == c[b]["drained"] == "true"
    ]
    return max(float(x["total_max"]) for x, _ in rows), max(float(y["total_max"]) for _, y in rows)


def loss_margins(
    cells: dict[Key, dict[str, dict[str, str]]], proposed: str, others: list[str], metric: str
) -> dict[Key, float]:
    """Cells the proposed strategy did not win, with how far it was behind the best baseline."""
    out = {}
    for k, cell in cells.items():
        if not wins_all(cell, proposed, others, metric):
            best = min(float(cell[o][metric]) for o in others if cell[o]["drained"] == "true")
            out[k] = round(float(cell[proposed][metric]) - best, 3)
    return out


def p_value(won: int, lost: int) -> float:
    return sign_test(won, lost)
