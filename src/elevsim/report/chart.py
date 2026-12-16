"""A grouped bar chart as plain SVG text: no plotting library, the same bytes on every machine."""

from __future__ import annotations

from html import escape

# Categorical slots 1-4 on a white surface; text stays in the text inks.
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]
SURFACE, INK, INK2, GRID = "#ffffff", "#191919", "#666666", "#e6e6e6"
W, H = 760, 360
LEFT, RIGHT, TOP, BOTTOM = 56, 16, 64, 44
BAR, GAP = 22, 2


def _nice_max(v: float) -> int:
    step = 50 if v <= 300 else 100
    return int(-(-v // step) * step)


def grouped_bars(
    title: str,
    groups: list[str],
    series: list[str],
    values: list[list[float]],
    unit: str,
    labelled: int = 0,
) -> str:
    """values[g][s] is the bar of series s in group g. Series `labelled` shows its values."""
    if len(series) > len(SERIES):
        raise ValueError(f"at most {len(SERIES)} series")
    top = _nice_max(max(max(row) for row in values))
    plot_w, plot_h = W - LEFT - RIGHT, H - TOP - BOTTOM
    step = 50 if top <= 300 else 100
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" '
        f'height="{H}" font-family="system-ui,-apple-system,Segoe UI,sans-serif" '
        f'role="img" aria-label="{escape(title)}">',
        f'<rect width="{W}" height="{H}" rx="8" fill="{SURFACE}"/>',
        f'<text x="{LEFT}" y="24" font-size="15" font-weight="600" fill="{INK}">'
        f"{escape(title)}</text>",
    ]
    x = LEFT
    for i, name in enumerate(series):
        out.append(
            f'<rect x="{x}" y="38" width="10" height="10" rx="2" fill="{SERIES[i]}"/>'
            f'<text x="{x + 14}" y="47" font-size="12" fill="{INK2}">{escape(name)}</text>'
        )
        x += 14 + round(6.4 * len(name)) + 20
    for tick in range(0, top + 1, step):
        y = TOP + plot_h - plot_h * tick / top
        out.append(
            f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}"/>'
            f'<text x="{LEFT - 6}" y="{y + 4:.1f}" font-size="11" fill="{INK2}" '
            f'text-anchor="end">{tick}</text>'
        )
    out.append(
        f'<text x="14" y="{TOP + plot_h / 2:.1f}" font-size="11" fill="{INK2}" '
        f'transform="rotate(-90 14 {TOP + plot_h / 2:.1f})" text-anchor="middle">'
        f"{escape(unit)}</text>"
    )
    group_w = plot_w / len(groups)
    cluster = len(series) * BAR + (len(series) - 1) * GAP
    for g, (name, row) in enumerate(zip(groups, values, strict=True)):
        gx = LEFT + g * group_w + (group_w - cluster) / 2
        for s, v in enumerate(row):
            h = plot_h * v / top
            bx, by = gx + s * (BAR + GAP), TOP + plot_h - h
            out.append(
                f'<path d="{_bar(bx, by, h)}" fill="{SERIES[s]}">'
                f"<title>{escape(series[s])}, {escape(name)}: {v:.1f} {escape(unit)}</title></path>"
            )
            if s == labelled:
                out.append(
                    f'<text x="{bx + BAR / 2:.1f}" y="{by - 5:.1f}" font-size="11" '
                    f'fill="{INK}" text-anchor="middle">{v:.0f}</text>'
                )
        out.append(
            f'<text x="{LEFT + g * group_w + group_w / 2:.1f}" y="{H - BOTTOM + 18}" '
            f'font-size="12" fill="{INK}" text-anchor="middle">{escape(name)}</text>'
        )
    out.append(
        f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{TOP + plot_h}" y2="{TOP + plot_h}" '
        f'stroke="{INK2}"/>'
    )
    out.append("</svg>")
    return "\n".join(out) + "\n"


def _bar(x: float, y: float, h: float) -> str:
    """A bar with 4 px rounded data end, square at the baseline."""
    r = min(4.0, h, BAR / 2)
    base = y + h
    return (
        f"M{x:.1f},{base:.1f}V{y + r:.1f}Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f}"
        f"H{x + BAR - r:.1f}Q{x + BAR:.1f},{y:.1f} {x + BAR:.1f},{y + r:.1f}V{base:.1f}Z"
    )
