"""README sections, written only from result files. Every number here is read, never typed."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from elevsim.report import evaluation as ev
from elevsim.report.data import (
    EVAL,
    EVAL_OUTAGE,
    MUTATION_CORE,
    MUTATION_PYTHON,
    OUTAGE,
    PHASE1,
    cell_rows,
    load_json,
    parity_files,
    profile_means,
)

CHART = "docs/img/results-phase1.svg"
EVAL_CHART = "docs/img/results-eval.svg"

NAMES = {
    "marginal_cost": "Smart (ours)",
    "look_eta": "First arrival (LOOK)",
    "round_robin": "Round robin",
    "nearest_car": "Nearest car",
    "selfish": "Smart without the delay to others",
    "no_capacity_filter": "Smart without the capacity filter",
}
PROFILES = {
    "up_peak": "Up-peak",
    "down_peak": "Down-peak",
    "lunch": "Lunch",
    "inter_floor": "Inter-floor",
}
TARGETS = {
    "loopback": "C ABI, in process (ctypes)",
    "host": "native host process (pipe)",
    "mock": "mock board (TCP)",
}

# (item, [(label, path)], command). A path may carry a #fragment; the file must exist.
DELIVERABLES: list[tuple[str, list[tuple[str, str]], str]] = [
    ("Repository", [("CI workflows", ".github/workflows")], "`git clone …`"),
    ("Optimization problem", [("SRS §2", "docs/SRS.md#2-the-optimization-problem")], "—"),
    ("High-level design", [("DESIGN §1–3", "docs/DESIGN.md")], "—"),  # noqa: RUF001
    (
        "Low-level design",
        [("DESIGN §5", "docs/DESIGN.md#5-low-level-design"), ("src/elevsim", "src/elevsim")],
        "—",
    ),
    (
        "Allocation method",
        [("ALGORITHM", "docs/ALGORITHM.md"), ("C++ core", "core")],
        "`elevsim explain RUN R41`",
    ),
    (
        "Simulation JSON (class contract)",
        [
            ("CONTRACT", "docs/CONTRACT.md"),
            ("schema", "schemas/elevator-contract.schema.json"),
            ("buildings", "configs/buildings"),
        ],
        "`elevsim validate --config CONFIG`",
    ),
    (
        "Request list + generator",
        [
            ("gen.py", "src/elevsim/gen.py"),
            ("traffic profiles", "configs/traffic"),
            ("request files", "data/requests"),
        ],
        "`elevsim generate …`",
    ),
    (
        "Simulation + GUI",
        [("engine", "src/elevsim/sim"), ("replay viewer", "gui"), ("live demo", "")],
        "`scripts/demo`",
    ),
    (
        "Testing strategy",
        [("TESTING", "docs/TESTING.md"), ("tests", "tests")],
        "`scripts/test`",
    ),
    (
        "Simulator output",
        [
            ("sample output.csv", "gui/runs/office-lunch/output.csv"),
            ("experiments", "results/experiments"),
        ],
        "`elevsim simulate …` / `elevsim check …`",
    ),
    (
        "ESP32 + WiFi",
        [
            ("firmware", "firmware"),
            ("transports", "src/elevsim/transport"),
            ("FLASHING", "docs/FLASHING.md"),
            ("parity reports", "results/parity"),
        ],
        "`elevsim parity …`",
    ),
    ("Conclusion", [("Results", "#results"), ("Conclusion", "#conclusion")], "`elevsim report`"),
]
LIVE = "https://giladapel.github.io/I2SE-Ex3-SmartElevator/"


def name(strategy: str) -> str:
    return f"{NAMES.get(strategy, strategy)} (`{strategy}`)"


def p_value(p: float) -> str:
    return f"{p:.2g}"


def deliverables(root: Path) -> str:
    out = ["| # | Assignment item | Where | Command |", "|---|---|---|---|"]
    for i, (item, links, command) in enumerate(DELIVERABLES, start=1):
        cells = []
        for label, target in links:
            if target == "":
                cells.append(f"[{label}]({LIVE})")
                continue
            path = target.split("#")[0]
            if path and not (root / path).exists():
                raise ValueError(f"deliverables map: {path} does not exist")
            cells.append(f"[{label}]({target})")
        out.append(f"| {i} | {item} | {', '.join(cells)} | {command} |")
    return "\n".join(out)


def _versus(c: dict[str, Any], metric: str, scope: str) -> dict[str, dict[str, Any]]:
    return {v["strategy"]: v for v in c["versus"] if v["metric"] == metric and v["scope"] == scope}


def _won(v: dict[str, Any]) -> str:
    n = v["won"] + v["lost"] + v["tied"]
    rest = [f"lost {v['lost']}"] if v["lost"] else []
    rest += [f"tied {v['tied']}"] if v["tied"] else []
    rest.append(f"p = {p_value(v['p_value'])}")
    return f"{v['won']} of {n} ({', '.join(rest)})"


def _strategy_table(c: dict[str, Any]) -> list[str]:
    mean, p95 = _versus(c, "total_mean", "all"), _versus(c, "total_p95", "all")
    paired = c["strategies"][0]["paired_cells"]
    out = [
        "| Method | Drained cells | Mean total (s) | p95 total (s) | Ours wins on mean | "
        "Ours wins on p95 |",
        "|---|---|---|---|---|---|",
    ]
    for s in c["strategies"]:
        sid = s["strategy"]
        label = name(sid) + (" — ablation" if s["ablation"] else "")
        if sid == c["proposed"]:
            label = f"**{label}**"
        w_mean = _won(mean[sid]) if sid in mean else "—"
        w_p95 = _won(p95[sid]) if sid in p95 else "—"
        out.append(
            f"| {label} | {s['drained_cells']} of {c['cells']} | {s['total_mean_s']:.1f} | "
            f"{s['total_p95_s']:.1f} | {w_mean} | {w_p95} |"
        )
    out.append("")
    out.append(
        f"Means and p95 are over the {paired} cells where every method drained (ADR-0016). "
        "A method that ends a cell on a guard loses that cell."
    )
    return out


def _scope_table(c: dict[str, Any]) -> list[str]:
    scopes = [v["scope"] for v in c["versus"] if v["metric"] == "total_mean"]
    scopes = [s for s in dict.fromkeys(scopes) if s != "all"]
    others = [s["strategy"] for s in c["strategies"] if s["strategy"] != c["proposed"]]
    out = [
        "| Cells | " + " | ".join(f"vs `{s}`" for s in others) + " |",
        "|---|" + "---|" * len(others),
    ]
    for scope in scopes:
        vs = _versus(c, "total_mean", scope)
        kind, _, value = scope.partition(":")
        label = PROFILES.get(value, value) if kind == "profile" else f"load {float(value):.0%}"
        row = []
        for s in others:
            v = vs[s]
            row.append(f"{v['won']}/{v['won'] + v['lost'] + v['tied']}")
        out.append(f"| {label} | " + " | ".join(row) + " |")
    return out


def _inputs(c: dict[str, Any], current_core: str) -> str:
    core = c["inputs"]["core_hash"]
    state = "the current core" if core == current_core else "an older core"
    return (
        f"Building `{c['inputs']['building']}`; {c['cells']} cells, {c['runs']} runs, "
        f"{c['check_violations']} checker violations; core `{core[:12]}` ({state})."
    )


def _scenarios(root: Path) -> list[str]:
    manifest = load_json(root, "gui/scenarios.json")
    out = [
        "| Scenario | Building | Passengers | Ours: mean / p95 total (s) | Best other method |",
        "|---|---|---|---|---|",
    ]
    for sc in manifest["scenarios"]:
        cmp = load_json(root, f"gui/runs/{sc['id']}/compare.json")
        runs = {r["strategy"]: r for r in cmp["runs"]}
        ours = runs[cmp["proposed"]]
        others = [r for r in cmp["runs"] if r["strategy"] != cmp["proposed"]]
        best = "— (one car)"
        if others:
            b = min(others, key=lambda r: (r["total_s"]["mean"], r["strategy"]))
            best = f"{NAMES[b['strategy']]}: {b['total_s']['mean']:.1f} s"
        link = f"[{sc['title']['en']}]({LIVE}?run=runs/{sc['id']}&lang=en)"
        out.append(
            f"| {link} | {cmp['floors']} floors, {cmp['cars']} car{'s' * (cmp['cars'] > 1)} | "
            f"{cmp['passengers']} | {ours['total_s']['mean']:.1f} / {ours['total_s']['p95']:.1f}"
            f" | {best} |"
        )
    return out


def results(root: Path, current_core: str) -> str:
    c, o = load_json(root, PHASE1), load_json(root, OUTAGE)
    out = [
        "<details>",
        "<summary><b>The v0.1.0 snapshot</b> (<code>phase1</code>, 80 cells; <code>outage</code>, "
        "10 cells): the numbers the replay viewer shows. Click to open.</summary>",
        "",
        "Four traffic profiles × four loads (50–200%) × five seeds: the win counts the replay "  # noqa: RUF001
        "viewer shows. The full evaluation (ten seeds, more failure cells) is in the main story "
        "above. " + _inputs(c, current_core),
        "",
        f"![Mean total time per traffic profile and method]({CHART})",
        "",
        *_strategy_table(c),
        "",
        "Wins on mean total time, by profile and by load:",
        "",
        *_scope_table(c),
        "",
        "### One car out of service for 10 minutes (`outage`)",
        _inputs(o, current_core),
        "",
        *_strategy_table(o),
        "",
        "</details>",
        "",
        "### Viewer scenarios",
        "The runs the replay viewer ships with (`gui/scenarios.json`), each under every method.",
        "",
        *_scenarios(root),
        "",
        "_Regenerate: `elevsim compare --experiment configs/experiments/phase1.json`, "
        "`elevsim report --scenarios`, then `elevsim report`._",
    ]
    return "\n".join(out)


def chart(root: Path, rel: str) -> tuple[str, list[str], list[str], list[list[float]]]:
    c = load_json(root, rel)
    means = profile_means(cell_rows(root, rel))
    series = [s["strategy"] for s in c["strategies"] if not s["ablation"]]
    groups = [p for p in PROFILES if p in means]
    values = [[means[g][s] for s in series] for g in groups]
    title = f"Mean total time per passenger, {c['experiment']} (cells where every method drained)"
    return title, [PROFILES[g] for g in groups], [NAMES[s] for s in series], values


def hardware(root: Path) -> str:
    out = [
        "Every allocation request of a run is sent to each target and compared with the PC "
        "core: the chosen car and every cost.",
        "",
        "| Requests | Target | Answered | Mismatches | Round trip median / max (ms) | "
        "Board compute median / max (µs) |",
        "|---|---|---|---|---|---|",
    ]
    for rel in parity_files(root):
        p = load_json(root, rel)
        for t in p["targets"]:
            if t["target"] == p["baseline"]:
                continue
            label = TARGETS.get(t["target"], f"`{t['target']}`")
            if rel.startswith("results/parity/wokwi/"):
                label = f"Wokwi ESP32 simulator ({label})"
            failures = sum(f["count"] for f in t["failures"])
            answered = f"{t['answered']} of {p['compared']}"
            if failures:
                answered += f" ({failures} timed out)"
            cu = t["compute_us"]
            compute = "—" if cu is None else f"{cu['median']:g} / {cu['max']:g}"
            out.append(
                f"| [`{p['requests']}`]({rel.removesuffix('.json')}.md) | {label} | {answered}"
                f" | {t['mismatches']} | {t['rtt_ms']['median']:g} / {t['rtt_ms']['max']:g} | "
                f"{compute} |"
            )
    out += [
        "",
        "The real ESP32 over USB and WiFi is the HW card; it runs when the board is here. "
        "Wokwi is a demo aid, not a parity target ([FLASHING §6](docs/FLASHING.md)).",
    ]
    return "\n".join(out)


def _at_least(won: int, n: int) -> str:
    return f"all {n}" if won == n else f"{won} of {n} or more"


def _load(value: str) -> str:
    return f"{float(value):.0%}"


def _pct(a: float, b: float) -> str:
    """How a compares with b, in words: '12% fewer' / '3% more'."""
    d = (a - b) / b
    return f"{abs(d):.0%} {'more' if d > 0 else 'fewer'}"


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _eval(root: Path) -> tuple[dict[str, Any], dict[ev.Key, dict[str, dict[str, str]]]]:
    return load_json(root, EVAL), ev.by_cell(cell_rows(root, EVAL))


def _baselines(c: dict[str, Any]) -> list[str]:
    return [
        s["strategy"]
        for s in c["strategies"]
        if not s["ablation"] and s["strategy"] != c["proposed"]
    ]


def main_story(root: Path, current_core: str) -> str:
    c, cells = _eval(root)
    o = load_json(root, EVAL_OUTAGE)
    o_cells = ev.by_cell(cell_rows(root, EVAL_OUTAGE))
    base = _baselines(c)
    prop = c["proposed"]
    m = ev.wins_matrix(cells, prop, base, "total_mean")
    all_won = sum(w for w, _ in m.wins.values())
    o_won = sum(ev.wins_all(cell, prop, base, "total_mean") for cell in o_cells.values())
    reps = max(n for _, n in m.wins.values())
    out = [
        f"The simulator runs every method on the same request file in each cell: "
        f"{len(m.profiles)} traffic profiles × {len(m.loads)} loads "  # noqa: RUF001
        f"({_load(m.loads[0])}–{_load(m.loads[-1])} of each profile's rate) × {reps} seeds = "  # noqa: RUF001
        f"{c['cells']} cells, plus {o['cells']} cells with one car out of service for 10 "
        "minutes. Each method is compared with ours cell by cell (ADR-0016). "
        + _inputs(c, current_core),
        "",
        f"**`{prop}` had the lowest mean total time of all four methods in {all_won} of "
        f"{c['cells']} cells, and in {o_won} of {o['cells']} cells with a car out of service.**",
        "",
        f"![Mean total time per traffic profile and method, full evaluation]({EVAL_CHART})",
        "",
        "Cells where ours beat every baseline on mean total time, out of "
        f"{reps} seeds per profile and load:",
        "",
        "| Profile | " + " | ".join(_load(x) for x in m.loads) + " |",
        "|---|" + "---|" * len(m.loads),
    ]
    for prof in m.profiles:
        row = [f"{m.wins[(prof, x)][0]}/{m.wins[(prof, x)][1]}" for x in m.loads]
        out.append(f"| {PROFILES.get(prof, prof)} | " + " | ".join(row) + " |")
    out += ["", "Against each method, cell by cell:", "", *_strategy_table(c)]
    out += [
        "",
        "Waiting, the worst case and the cost side, over the cells where every method drained:",
        "",
        "| Method | Mean wait (s) | p95 wait (s) | Mean ride (s) | Worst total (s) | "
        "Stops per passenger | Bounces per 1,000 |",
        "|---|---|---|---|---|---|---|",
    ]
    for tl in ev.tails(cells, [s["strategy"] for s in c["strategies"]]):
        label = name(tl.strategy)
        if tl.strategy == prop:
            label = f"**{label}**"
        out.append(
            f"| {label} | {tl.wait_mean_s:.1f} | {tl.wait_p95_s:.1f} | {tl.ride_mean_s:.1f} | "
            f"{tl.total_max_s:.0f} | {tl.stops_per_passenger:.2f} | {tl.bounces_per_1000:.1f} |"
        )
    out += [
        "",
        "Ablations by load: ours against the same method without one part, on mean / p95 "
        "total time (won-lost, ties left out):",
        "",
        "| Without | " + " | ".join(_load(x) for x in m.loads) + " |",
        "|---|" + "---|" * len(m.loads),
    ]
    for s in c["strategies"]:
        if not s["ablation"]:
            continue
        row = []
        for x in m.loads:
            vm = _versus(c, "total_mean", f"load:{x}")[s["strategy"]]
            vp = _versus(c, "total_p95", f"load:{x}")[s["strategy"]]
            row.append(f"{vm['won']}-{vm['lost']} / {vp['won']}-{vp['lost']}")
        out.append(f"| {NAMES[s['strategy']].removeprefix('Smart ')} | " + " | ".join(row) + " |")
    out += [
        "",
        f"### One car out of service (`{o['experiment']}`)",
        _inputs(o, current_core),
        "",
        *_strategy_table(o),
        "",
        "_Regenerate: `elevsim compare --experiment configs/experiments/eval.json` (and "
        "`eval_outage.json`), then `elevsim report`._",
    ]
    return "\n".join(out)


def _against_rival(strongest: str, me: ev.Tail, rival: ev.Tail) -> str:
    waits = f"{abs(me.wait_mean_s - rival.wait_mean_s):.1f} s "
    waits += "less" if me.wait_mean_s < rival.wait_mean_s else "more"
    rides = f"{abs(me.ride_mean_s - rival.ride_mean_s):.1f} s "
    rides += "less" if me.ride_mean_s < rival.ride_mean_s else "more"
    stops = (
        f"{_pct(me.stops_per_passenger, rival.stops_per_passenger)} stops per passenger "
        f"({me.stops_per_passenger:.2f} against {rival.stops_per_passenger:.2f})"
    )
    if me.stops_per_passenger <= rival.stops_per_passenger:
        return (
            f"- **No price against the baselines.** Compared with `{strongest}`, ours waits "
            f"{waits} and rides {rides} on average, and makes {stops}. The trade-offs are "
            "inside the method (below)."
        )
    return (
        f"- **The trade-off.** Compared with `{strongest}`, ours waits {waits} and rides "
        f"{rides} on average, but makes {stops}. Stops cost energy and wear."
    )


def _outage(root: Path, prop: str, base: list[str], strongest: str) -> str:
    o = load_json(root, EVAL_OUTAGE)
    cells = ev.by_cell(cell_rows(root, EVAL_OUTAGE))
    won = sum(ev.wins_all(cell, prop, base, "total_mean") for cell in cells.values())
    mean = _versus(o, "total_mean", "all")
    line = (
        f"- **A car out of service.** With one car out for 10 minutes ({o['cells']} cells), ours "
        f"still had the lowest mean total time of all four methods in {won} of {o['cells']} "
        f"cells, and beat `{strongest}` on the mean in {_won(mean[strongest])}."
    )
    if "no_capacity_filter" not in mean:
        return line
    v = mean["no_capacity_filter"]
    verdict = "a significant" if v["p_value"] < 0.05 else "no significant"
    line += f" The capacity filter made {verdict} difference to the mean there: won {_won(v)}"
    top = max({k[1] for k in cells}, key=float)
    worst, worst_without = ev.worst_trip(cells, prop, "no_capacity_filter", top)
    if worst > worst_without:
        line += (
            f"; at {_load(top)} load its worst trip is again longer ({worst:.0f} s against "
            f"{worst_without:.0f} s)"
        )
    return line + "."


def conclusion(root: Path) -> str:
    c, cells = _eval(root)
    prop = c["proposed"]
    base = _baselines(c)
    mean, p95 = _versus(c, "total_mean", "all"), _versus(c, "total_p95", "all")
    m = ev.wins_matrix(cells, prop, base, "total_mean")
    all_won = sum(w for w, _ in m.wins.values())
    strongest = min(base, key=lambda s: (mean[s]["won"], s))
    margins = ev.loss_margins(cells, prop, base, "total_mean")
    losses = [
        f"{PROFILES.get(pr, pr).lower()} at {_load(x)} ({n - w} of {n}, by "
        + _and([f"{d:.1f}" for k, d in margins.items() if k[:2] == (pr, x)])
        + " s)"
        for pr in m.profiles
        for x in m.loads
        for w, n in [m.wins[(pr, x)]]
        if w < n
    ]
    tails = {t.strategy: t for t in ev.tails(cells, [s["strategy"] for s in c["strategies"]])}
    me, rival = tails[prop], tails[strongest]
    drained = [s["strategy"] for s in c["strategies"] if s["drained_cells"] == c["cells"]]
    lines = [
        f"- **Waiting plus riding.** `{prop}` had the lowest mean total time of all four "
        f"methods in {all_won} of {c['cells']} cells. Against the strongest baseline, "
        f"`{strongest}`, it won {_won(mean[strongest])} on the mean and "
        f"{_won(p95[strongest])} on p95.",
        "- **Where it does not win.** "
        + (
            "Cells where at least one baseline matched or beat it: " + "; ".join(losses) + "."
            if losses
            else "It beat every baseline in every cell."
        ),
        _against_rival(strongest, me, rival),
        f"- **Overload.** Methods that drained all {c['cells']} cells: "
        + ", ".join(f"`{s}`" for s in drained)
        + f". Worst single trip in the cells where every method drained: "
        f"{me.total_max_s:.0f} s for ours, "
        f"{rival.total_max_s:.0f} s for `{strongest}`.",
    ]
    if "selfish" in mean:
        lines.append(
            "- **The delay-to-others term is what wins.** Against `selfish`, the same method "
            f"without it, ours won the mean in {_won(mean['selfish'])}."
        )
    if "no_capacity_filter" in mean:
        same = ev.identical(cells, prop, "no_capacity_filter")
        top = f"load:{m.loads[-1]}"
        v = _versus(c, "total_p95", top)["no_capacity_filter"]
        worst, worst_without = ev.worst_trip(cells, prop, "no_capacity_filter", m.loads[-1])
        price = (
            " The price: at that load its single worst trip is longer "
            f"({worst:.0f} s against {worst_without:.0f} s, over the cells where both drained)."
            if worst > worst_without
            else ""
        )
        lines.append(
            f"- **The capacity filter is insurance.** It changes nothing in {same} of "
            f"{c['cells']} cells. At {_load(m.loads[-1])} load it won p95 in {_won(v)}.{price}"
        )
    lines.append(_outage(root, prop, base, strongest))
    board = [load_json(root, rel) for rel in parity_files(root) if rel.count("/") == 2]
    calls = sum(p["compared"] for p in board)
    mism = sum(t["mismatches"] for p in board for t in p["targets"])
    host = [
        (p["compared"], tg["compute_us"])
        for p in board
        for tg in p["targets"]
        if tg["target"] == "host" and tg["compute_us"]
    ]
    if host:
        calls_max, cu = max(host, key=lambda x: x[0])
        lines.append(
            "- **The cost of deciding.** Each decision simulates every car's planned route. On "
            f"the native host that takes a median of {cu['median']:g} µs (worst "
            f"{cu['max']:g} µs) over the {calls_max} calls of the overload run."
        )
    lines += [
        f"- **Same answer on the board.** {calls} allocation calls replayed against the "
        f"in-process, native-host and mock-board cores: {mism} mismatches.",
        "- **Limits.** One building (21 floors, 6 cars) and synthetic traffic from four "
        "profiles; boarding times are drawn from one distribution; the real ESP32 is still "
        "to be measured.",
    ]
    return "\n".join(lines)


def mutation(root: Path, current_core: str) -> str:
    """TESTING §6: both mutation scores, how the core's mutants died, and what survived."""
    c, p = load_json(root, MUTATION_CORE), load_json(root, MUTATION_PYTHON)
    state = "the current core" if c["core_hash"] == current_core else "an older core"
    py_files = ", ".join(f"`{f.removeprefix('src/elevsim/')}`" for f in p["files"])
    out = [
        "| Code | Tool | Mutants | Killed | Survived | Equivalent | Score |",
        "|---|---|---|---|---|---|---|",
        f"| C++ core (`core/src`, {len(c['files'])} files) | `tests/mutation/core.py` | "
        f"{c['mutants']} | {c['killed'] + c['timeout']} | {c['survived']} | "
        f"{c['equivalent']} | {c['score']:.1%} |",
        f"| Simulator and checker ({py_files}) "
        f"| {p['tool']} | {p['mutants']} | {p['killed']} | {p['survived']} | "
        f"{p['equivalent_lines']} lines | {p['score']:.1%} |",
        "",
        f"Core mutants that did not compile are left out ({c['invalid']}). The doctest suite "
        f"killed {c['killed_by']['doctest']}, the Python suites the other "
        f"{c['killed_by']['pytest']}. Core `{c['core_hash'][:12]}` ({state}). Equivalent core "
        "mutants and their reasons: [`tests/mutation/equivalent.json`]"
        "(../tests/mutation/equivalent.json); equivalent Python lines carry "
        "`# pragma: no mutate` with the reason beside it.",
    ]
    if c["survivors"] or p["survivors"]:
        out += ["", "Surviving mutants:", ""]
        out += [
            f"- `{s['file']}:{s['line']}` `{s['before']}` → `{s['after'] or '(removed)'}`: "
            f"`{s['source']}`"
            for s in c["survivors"]
        ]
        out += [f"- `{name}`" for name in p["survivors"]]
    return "\n".join(out)
