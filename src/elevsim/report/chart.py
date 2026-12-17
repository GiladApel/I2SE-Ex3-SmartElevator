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


Point = tuple[float, float]


def line_panels(
    title: str,
    panels: list[tuple[str, list[list[Point]], str]],
    series: list[str],
    x_unit: str,
    y_unit: str,
    labelled: int = 0,
) -> str:
    """Small multiples, two per row, on shared axes. panels[i] = (name, points per series, label);
    the line of series `labelled` carries the label at its last point."""
    if len(series) > len(SERIES):
        raise ValueError(f"at most {len(SERIES)} series")
    pts = [p for _, lines, _ in panels for line in lines for p in line]
    x_top = -(-max(x for x, _ in pts) // 10) * 10
    y_top = _nice_max(max(y for _, y in pts))
    y_step = 50 if y_top <= 300 else 100
    rows = -(-len(panels) // 2)
    pw, ph, gap_x, gap_y = 318, 150, 52, 70
    top0 = 96
    height = top0 + rows * (ph + gap_y) - 14
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height}" width="{W}" '
        f'height="{height}" font-family="system-ui,-apple-system,Segoe UI,sans-serif" '
        f'role="img" aria-label="{escape(title)}">',
        f'<rect width="{W}" height="{height}" rx="8" fill="{SURFACE}"/>',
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
    for i, (name, lines, label) in enumerate(panels):
        px = LEFT + (i % 2) * (pw + gap_x)
        py = top0 + (i // 2) * (ph + gap_y)

        def sx(v: float, px: float = px) -> float:
            return px + pw * v / x_top

        def sy(v: float, py: float = py) -> float:
            return py + ph - ph * v / y_top

        out.append(
            f'<text x="{px}" y="{py - 8}" font-size="13" font-weight="600" fill="{INK}">'
            f"{escape(name)}</text>"
        )
        for tick in range(0, y_top + 1, y_step):
            out.append(
                f'<line x1="{px}" x2="{px + pw}" y1="{sy(tick):.1f}" y2="{sy(tick):.1f}" '
                f'stroke="{GRID}"/><text x="{px - 6}" y="{sy(tick) + 4:.1f}" font-size="11" '
                f'fill="{INK2}" text-anchor="end">{tick}</text>'
            )
        for tick in range(0, int(x_top) + 1, 10):
            out.append(
                f'<text x="{sx(tick):.1f}" y="{py + ph + 16}" font-size="11" fill="{INK2}" '
                f'text-anchor="middle">{tick}</text>'
            )
        out.append(
            f'<line x1="{px}" x2="{px + pw}" y1="{py + ph}" y2="{py + ph}" stroke="{INK2}"/>'
        )
        for s, line in enumerate(lines):
            if not line:
                continue
            d = " ".join(f"{sx(a):.1f},{sy(b):.1f}" for a, b in line)
            out.append(
                f'<polyline points="{d}" fill="none" stroke="{SERIES[s]}" stroke-width="2" '
                'stroke-linejoin="round" stroke-linecap="round"/>'
            )
            for a, b in line:
                out.append(
                    f'<circle cx="{sx(a):.1f}" cy="{sy(b):.1f}" r="4" fill="{SERIES[s]}" '
                    f'stroke="{SURFACE}" stroke-width="2"><title>{escape(series[s])}, '
                    f"{escape(name)}: {a:.1f} {escape(x_unit)}, {b:.0f} {escape(y_unit)}"
                    "</title></circle>"
                )
            if s == labelled:
                a, b = line[-1]
                out.append(
                    f'<text x="{sx(a):.1f}" y="{sy(b) - 10:.1f}" font-size="11" fill="{INK}" '
                    f'text-anchor="middle">{escape(label)}</text>'
                )
    last = top0 + (rows - 1) * (ph + gap_y) + ph
    out.append(
        f'<text x="{W / 2:.0f}" y="{last + 36}" font-size="11" fill="{INK2}" '
        f'text-anchor="middle">{escape(x_unit)}</text>'
    )
    out.append(
        f'<text x="14" y="{top0 + (last - top0) / 2:.1f}" font-size="11" fill="{INK2}" '
        f'transform="rotate(-90 14 {top0 + (last - top0) / 2:.1f})" text-anchor="middle">'
        f"{escape(y_unit)}</text>"
    )
    out.append("</svg>")
    return "\n".join(out) + "\n"
