"""Server-drawn SVG charts: no chart library, no external requests, crisp at any size."""
from __future__ import annotations

import math
from html import escape

from markupsafe import Markup


def compact_money(cents: float) -> str:
    r = cents / 100
    if r >= 1_000_000:
        return f"R{r / 1_000_000:.1f}m".replace(".0m", "m")
    if r >= 1_000:
        return f"R{r / 1_000:.1f}k".replace(".0k", "k")
    return f"R{r:.0f}"


def _nice_max(v: float) -> float:
    if v <= 0:
        return 1
    exp = 10 ** math.floor(math.log10(v))
    for m in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        if v <= m * exp:
            return m * exp
    return 10 * exp


def bar_chart(labels: list[str], series: list[tuple[str, list[float], str]], money: bool = False,
              height: int = 250, width: int = 680) -> Markup:
    """Grouped bars. series = [(name, values, colour)]. Hover a bar to see its value."""
    left, right, top, bottom = (56 if money else 36), 8, 14, 30
    pw, ph = width - left - right, height - top - bottom
    peak = max([v for _, vals, _ in series for v in vals] or [0])
    top_v = _nice_max(peak) if not (not money and peak < 4) else 4
    fmt = compact_money if money else (lambda v: f"{v:g}")
    out = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{escape(", ".join(n for n, _, _ in series))} by month">']
    for i in range(5):
        y = top + ph - ph * i / 4
        out.append(f'<line x1="{left}" x2="{width - right}" y1="{y:.1f}" y2="{y:.1f}" stroke="#eef1f6" stroke-width="1"/>')
        out.append(f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="11" fill="#8a94ad">'
                   f'{escape(fmt(top_v * i / 4))}</text>')
    n, k = max(len(labels), 1), max(len(series), 1)
    group = pw / n
    bw = min(26, group * 0.72 / k)
    for gi, label in enumerate(labels):
        gx = left + gi * group + (group - bw * k - 4 * (k - 1)) / 2
        for si, (name, vals, colour) in enumerate(series):
            v = vals[gi] if gi < len(vals) else 0
            h = 0 if not top_v else ph * v / top_v
            x, y = gx + si * (bw + 4), top + ph - h
            tip = f"{name}, {label}: {fmt(v) if money else int(v)}"
            out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{max(h, 0):.1f}" rx="4" fill="{colour}">'
                       f'<title>{escape(tip)}</title></rect>')
        out.append(f'<text x="{left + gi * group + group / 2:.1f}" y="{height - 9}" text-anchor="middle" '
                   f'font-size="11.5" fill="#5b6785">{escape(label)}</text>')
    out.append("</svg>")
    return Markup("".join(out))


def donut(parts: list[tuple[str, float, str]], size: int = 150) -> Markup:
    """A ring split into parts = [(name, value, colour)]."""
    total = sum(v for _, v, _ in parts)
    r, c = 52, 2 * math.pi * 52
    out = [f'<svg viewBox="0 0 {size} {size}" role="img" aria-label="Quote outcomes">',
           f'<circle cx="{size / 2}" cy="{size / 2}" r="{r}" fill="none" stroke="#eef1f6" stroke-width="18"/>']
    offset = 0.0
    for name, v, colour in parts:
        if not total or not v:
            continue
        length = c * v / total
        out.append(f'<circle cx="{size / 2}" cy="{size / 2}" r="{r}" fill="none" stroke="{colour}" stroke-width="18" '
                   f'stroke-dasharray="{length:.2f} {c - length:.2f}" stroke-dashoffset="{-offset:.2f}" '
                   f'transform="rotate(-90 {size / 2} {size / 2})"><title>{escape(name)}: {v:g}</title></circle>')
        offset += length
    out.append("</svg>")
    return Markup("".join(out))
