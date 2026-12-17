"""docs/CAPACITY.md sections and the capacity curves chart, read from `results/capacity/`."""

from __future__ import annotations

from typing import Any

from elevsim.report.chart import Point, line_panels
from elevsim.report.sections import NAMES, PROFILES

DOC = "docs/CAPACITY.md"
CURVES = "docs/img/capacity-curves.svg"

Result = dict[str, Any]


def _results(cap: dict[str, Any]) -> dict[tuple[str, str], Result]:
    return {(r["profile"], r["strategy"]): r for r in cap["results"]}


def _order(cap: dict[str, Any], key: str) -> list[str]:
    return list(dict.fromkeys(r[key] for r in cap["results"]))


def _pct(new: float, old: float) -> str:
    return f"{(new / old - 1) * 100:+.0f}%"


def proposed(wi: dict[str, Any]) -> str:
    return str(wi["strategy"])


def best_baseline(cap: dict[str, Any], profile: str, prop: str) -> Result:
    rows = [r for (p, s), r in _results(cap).items() if p == profile and s != prop]
    return max(rows, key=lambda r: r["calls_per_min"])


def chart(cap: dict[str, Any], prop: str) -> str:
    res = _results(cap)
    strategies = _order(cap, "strategy")
    panels: list[tuple[str, list[list[Point]], str]] = []
    for prof in _order(cap, "profile"):
        lines = [
            [
                (p["calls_per_min"], p["total_mean_s"])
                for p in res[(prof, s)]["probes"]
                if p["sustainable"]
            ]
            for s in strategies
        ]
        panels.append((PROFILES[prof], lines, f"λ* {res[(prof, prop)]['calls_per_min']:.1f}"))
    return line_panels(
        "Mean total time as the arrival rate rises, up to each method's limit",
        panels,
        [NAMES[s] for s in strategies],
        "calls per minute",
        "seconds",
        labelled=strategies.index(prop),
    )


def curves(cap: dict[str, Any], prop: str) -> str:
    res = _results(cap)
    strategies = _order(cap, "strategy")
    c = cap["criterion"]
    out = [
        f"![Mean total time against arrival rate, per traffic profile and method]"
        f"({CURVES.removeprefix('docs/')})",
        "",
        f"Each point is a load the search ran, averaged over {c['seeds']} seeds; a line stops at "
        "the last sustainable load. λ* is the midpoint of the final bracket, within "
        f"±{c['tolerance'] * 100:.0f}%, in calls per minute.",
        "",
        "| Profile | "
        + " | ".join(NAMES[s] for s in strategies)
        + " | Ours vs the best baseline |",
        "|---|" + "---|" * (len(strategies) + 1),
    ]
    for prof in _order(cap, "profile"):
        top = max(res[(prof, s)]["calls_per_min"] for s in strategies)
        cells = []
        for s in strategies:
            v = res[(prof, s)]["calls_per_min"]
            cells.append(f"**{v:.1f}**" if v == top else f"{v:.1f}")
        best = best_baseline(cap, prof, prop)
        gain = _pct(res[(prof, prop)]["calls_per_min"], best["calls_per_min"])
        cells.append(f"{gain} ({NAMES[best['strategy']]})")
        out.append(f"| {PROFILES[prof]} | " + " | ".join(cells) + " |")
    out += [
        "",
        f"_Core `{cap['inputs']['core_hash'][:12]}`, building `{cap['inputs']['building']}`. "
        "Regenerate: `elevsim capacity --spec configs/capacity/office.json`, then "
        "`elevsim report`._",
    ]
    return "\n".join(out)


def whatif_table(cap: dict[str, Any], wi: dict[str, Any]) -> str:
    prop = proposed(wi)
    res = _results(cap)
    profiles = _order(cap, "profile")
    tol = cap["criterion"]["tolerance"]
    out = [
        "| Variant | Change | " + " | ".join(f"{PROFILES[p]} λ*" for p in profiles) + " |",
        "|---|---|" + "---|" * len(profiles),
        "| _baseline_ | 6 cars, as in §3 | "
        + " | ".join(f"{res[(p, prop)]['calls_per_min']:.1f}" for p in profiles)
        + " |",
    ]
    for v in wi["variants"]:
        got = {r["profile"]: r["calls_per_min"] for r in v["results"]}
        cells = [
            f"{got[p]:.1f} ({_pct(got[p], res[(p, prop)]['calls_per_min'])})" for p in profiles
        ]
        out.append(f"| `{v['id']}` | {v['change']} | " + " | ".join(cells) + " |")
    out += [
        "",
        f"λ* of `{prop}` in calls per minute, with the change from the baseline. Each limit is "
        f"within ±{tol * 100:.0f}%, so a change under ±{2 * tol * 100:.0f}% is within the two "
        "searches' resolution.",
        "",
        f"_Core `{wi['inputs']['core_hash'][:12]}`. Regenerate: `elevsim whatif --spec "
        "configs/capacity/whatif_office.json`, then `elevsim report`._",
    ]
    return "\n".join(out)


def _range(values: list[float]) -> str:
    lo, hi = min(values) * 100, max(values) * 100
    return f"{lo:+.0f}%" if round(lo) == round(hi) else f"{lo:+.0f}% to {hi:+.0f}%"


def _span(values: list[float]) -> str:
    """Magnitudes only, as a range: 18 to 22%."""
    lo, hi = sorted(round(abs(v) * 100) for v in (min(values), max(values)))
    return f"{lo}%" if lo == hi else f"{lo}–{hi}%"  # noqa: RUF001


def _names(profiles: list[str]) -> str:
    names = [PROFILES[p].lower() for p in profiles]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _split(a: dict[str, float], b: dict[str, float], band: float) -> dict[str, list[str]]:
    """Profiles where limit a is above, within `band` of, or below limit b."""
    out: dict[str, list[str]] = {"above": [], "same": [], "below": []}
    for p in a:
        d = a[p] / b[p] - 1
        out["same" if abs(d) <= band else "above" if d > 0 else "below"].append(p)
    return out


def _versus(label_a: str, label_b: str, s: dict[str, list[str]]) -> str:
    parts = []
    if s["above"]:
        parts.append(f"more than {label_b} in {_names(s['above'])}")
    if s["below"]:
        parts.append(
            f"less in {_names(s['below'])}"
            if parts
            else f"less than {label_b} in {_names(s['below'])}"
        )
    if s["same"]:
        parts.append(
            f"about the same in {_names(s['same'])}"
            if parts
            else f"about the same as {label_b} in {_names(s['same'])}"
        )
    return f"{label_a} adds " + "; ".join(parts) + "."


def findings(cap: dict[str, Any], wi: dict[str, Any]) -> str:
    prop = proposed(wi)
    res = _results(cap)
    profiles = _order(cap, "profile")
    band = 2 * cap["criterion"]["tolerance"]
    base = {p: res[(p, prop)]["calls_per_min"] for p in profiles}
    lam = {
        v["id"]: {r["profile"]: r["calls_per_min"] for r in v["results"]} for v in wi["variants"]
    }
    change = {v["id"]: v["change"] for v in wi["variants"]}
    delta = {v: [lam[v][p] / base[p] - 1 for p in profiles] for v in lam}
    method = [base[p] / best_baseline(cap, p, prop)["calls_per_min"] - 1 for p in profiles]
    ahead = sum(g > 0 for g in method)
    out = [
        f"- **The method.** `{prop}` sustains {_span(method)} more traffic than the best "
        f"baseline, ahead in {ahead} of {len(profiles)} profiles (§3)."
    ]
    gains = sorted((v for v in delta if min(delta[v]) >= 0), key=lambda v: -sum(delta[v]))
    if gains:
        top, *rest = gains
        line = f"- **The largest gain** is {change[top].lower()}: {_range(delta[top])}."
        if rest:
            low = rest[-1]
            line += f" The smallest is {change[low].lower()}: {_range(delta[low])}"
            line += " (within the resolution)." if max(delta[low]) <= band else "."
        out.append(line)
    if "plus_car" in lam:
        mean_car = sum(delta["plus_car"]) / len(profiles)
        mean_method = sum(method) / len(profiles)
        word = "more" if mean_method > mean_car else "less"
        out.append(
            f"- **Method or car.** On average over the profiles, `{prop}` gains {word} over the "
            f"best baseline ({mean_method * 100:+.0f}%) than a seventh car gains for "
            f"`{prop}` ({mean_car * 100:+.0f}%)."
        )
    if "express" in lam and "plus_car" in lam:
        out.append(
            "- **Express or ordinary.** "
            + _versus(
                "An express car", "an ordinary one", _split(lam["express"], lam["plus_car"], band)
            )
        )
    if "speed" in lam and "capacity" in lam:
        out.append(
            "- **Speed or size.** "
            + _versus("Speed +25%", "capacity +25%", _split(lam["speed"], lam["capacity"], band))
        )
    if "minus_car" in lam:
        best = {p: best_baseline(cap, p, prop)["calls_per_min"] for p in profiles}
        five = _versus(
            f"With five cars, `{prop}`",
            "the best baseline with six",
            _split(lam["minus_car"], best, band),
        )
        out.append(
            f"- **One car out of service** lowers the limit by {_span(delta['minus_car'])}. "
            + five.replace(" adds ", " sustains ", 1)
        )
    out.append(
        f"- Differences under ±{band * 100:.0f}% are within the search's resolution and are "
        'called "about the same".'
    )
    return "\n".join(out)


def readme(cap: dict[str, Any], wi: dict[str, Any]) -> str:
    prop = proposed(wi)
    res = _results(cap)
    profiles = _order(cap, "profile")
    ids = [v["id"] for v in wi["variants"]]
    lam = {
        v["id"]: {r["profile"]: r["calls_per_min"] for r in v["results"]} for v in wi["variants"]
    }
    out = [
        "The highest arrival rate each method sustains before the number of people in the "
        "building keeps growing (ADR-0017), and how that limit moves when the building changes. "
        f"λ* in calls per minute; curves, method and every limit: [CAPACITY.md]({DOC}).",
        "",
        "| Profile | Ours | Best baseline | " + " | ".join(f"`{i}`" for i in ids) + " |",
        "|---|---|---|" + "---|" * len(ids),
    ]
    for p in profiles:
        ours = res[(p, prop)]["calls_per_min"]
        best = best_baseline(cap, p, prop)
        cells = [f"{ours:.1f}", f"{best['calls_per_min']:.1f} ({NAMES[best['strategy']]})"]
        cells += [_pct(lam[i][p], ours) for i in ids]
        out.append(f"| {PROFILES[p]} | " + " | ".join(cells) + " |")
    out += ["", findings(cap, wi)]
    return "\n".join(out)
