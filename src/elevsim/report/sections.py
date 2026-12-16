"""README sections, written only from result files. Every number here is read, never typed."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from elevsim.report.data import OUTAGE, PHASE1, cell_rows, load_json, parity_files, profile_means

CHART = "docs/img/results-phase1.svg"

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
        "### Phase 1: paired experiment (`phase1`)",
        "Four traffic profiles × four loads (50–200%) × five seeds. Every method runs on the "  # noqa: RUF001
        "same request file in each cell. " + _inputs(c, current_core),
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
        "### Viewer scenarios",
        "The runs the replay viewer ships with (`gui/scenarios.json`), each under every method.",
        "",
        *_scenarios(root),
        "",
        "_Regenerate: `elevsim compare --experiment configs/experiments/phase1.json`, "
        "`elevsim report --scenarios`, then `elevsim report`._",
    ]
    return "\n".join(out)


def chart(root: Path) -> tuple[str, list[str], list[str], list[list[float]]]:
    c = load_json(root, PHASE1)
    means = profile_means(cell_rows(root, PHASE1))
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


def conclusion(root: Path) -> str:
    c = load_json(root, PHASE1)
    mean, p95 = _versus(c, "total_mean", "all"), _versus(c, "total_p95", "all")
    base = [
        s["strategy"]
        for s in c["strategies"]
        if not s["ablation"] and s["strategy"] != c["proposed"]
    ]
    worst_mean = min(base, key=lambda s: (mean[s]["won"], s))
    worst_p95 = min(base, key=lambda s: (p95[s]["won"], s))
    drained = [s["strategy"] for s in c["strategies"] if s["drained_cells"] == c["cells"]]
    board = [load_json(root, rel) for rel in parity_files(root) if rel.count("/") == 2]
    calls = sum(p["compared"] for p in board)
    mism = sum(t["mismatches"] for p in board for t in p["targets"])
    selfish = mean.get("selfish")
    loads = sorted({v["scope"] for v in c["versus"] if v["scope"].startswith("load:")})
    nocap = _versus(c, "total_p95", loads[-1]).get("no_capacity_filter") if loads else None
    lines = [
        f"- **Waiting plus riding.** Against the three baselines, `{c['proposed']}` had the "
        f"lower mean total time in {_at_least(mean[worst_mean]['won'], c['cells'])} cells "
        f"(fewest against `{worst_mean}`), and the lower p95 in "
        f"{_at_least(p95[worst_p95]['won'], c['cells'])}.",
        f"- **Overload.** Methods that drained all {c['cells']} cells: "
        + ", ".join(f"`{s}`" for s in drained)
        + ".",
    ]
    if selfish:
        lines.append(
            f"- **The delay-to-others term matters.** Against `selfish`, the same method "
            f"without it, ours won the mean in {_won(selfish)}."
        )
    if nocap:
        lines.append(
            f"- **The capacity filter.** Most cells are identical to `no_capacity_filter`. At "
            f"the highest load ({float(loads[-1].split(':')[1]):.0%}), ours won p95 in "
            f"{_won(nocap)}."
        )
    lines += [
        f"- **Same answer on the board.** {calls} allocation calls replayed against the "
        f"in-process, native-host and mock-board cores: {mism} mismatches.",
        "- **Limits.** One building in the experiment (21 floors, 6 cars); the real board is "
        "still to be measured. Card C13 widens the grid and writes the trade-off discussion.",
    ]
    return "\n".join(lines)
