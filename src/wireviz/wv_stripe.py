# -*- coding: utf-8 -*-
"""Two-color wires (e.g. GNWH) drawn as banded wires.

Graphviz draws a two-color wire as thin parallel lines [outline, A, B, A,
outline] (edges) or stacked 2 pt rectangles (wire bars in cable boxes).
A light center line B then looks like a gap in wire A. apply_stripes()
redraws the three inner lines as one wire of color A with bands of color B
across it. Each band has thin black edges, so light colors stay visible.
"""

import re
from typing import List, Tuple

PERIOD = 18.0  # length of one band plus one gap, in points
BAND = 6.0  # length of a band of the second color, in points
EDGE = 0.6  # black edge on each side of a band, in points

_PATH_RE = re.compile(
    r'^<path fill="none" stroke="([^"]+)" stroke-width="2" d="([^"]+)"/>$'
)
_POLY_RE = re.compile(r'^<polygon fill="([^"]+)" stroke="none" points="([^"]+)"/>$')


def banded(d: str, base: str, band: str, width: float) -> List[str]:
    """SVG paths that draw a wire of color base with bands of color band along d."""
    black_dash = f"{BAND + 2 * EDGE:.2f},{PERIOD - BAND - 2 * EDGE:.2f}"
    band_dash = f"{BAND:.2f},{PERIOD - BAND:.2f}"
    common = f'fill="none" stroke-width="{width:.2f}" d="{d}"'
    return [
        f'<path stroke="{base}" {common}/>',
        f'<path stroke="#000000" stroke-dasharray="{black_dash}" '
        f'stroke-dashoffset="{EDGE:.2f}" {common}/>',
        f'<path stroke="{band}" stroke-dasharray="{band_dash}" {common}/>',
    ]


def is_two_color(colors: List[str]) -> bool:
    """True for [outline, A, B, A, outline] with B different from A."""
    return len(colors) == 5 and colors[1] == colors[3] and colors[1] != colors[2]


def _runs(lines: List[str], regex) -> List[Tuple[int, list]]:
    """(start, matches) of each run of consecutive lines that match regex."""
    out, i = [], 0
    while i < len(lines):
        j = i
        while j < len(lines) and regex.match(lines[j]):
            j += 1
        if j > i:
            out.append((i, [regex.match(line) for line in lines[i:j]]))
            i = j
        else:
            i += 1
    return out


def apply_stripes(svg: str) -> str:
    """Redraw all two-color wires in a Graphviz SVG as banded wires."""
    lines = svg.split("\n")
    replace = {}  # line index -> new lines (the 3 inner lines of a wire)

    # Edges: 5 parallel 2 pt paths; the center path runs along the wire.
    for start, ms in _runs(lines, _PATH_RE):
        for k in range(0, len(ms) - 4, 5):
            colors = [m.group(1) for m in ms[k : k + 5]]
            if is_two_color(colors):
                d = ms[k + 2].group(2)
                replace[start + k + 1] = banded(d, colors[1], colors[2], 6)
                replace[start + k + 2] = []
                replace[start + k + 3] = []

    # Wire bars in cable boxes: 5 stacked 2 pt rectangles.
    for start, ms in _runs(lines, _POLY_RE):
        for k in range(0, len(ms) - 4, 5):
            colors = [m.group(1) for m in ms[k : k + 5]]
            if not is_two_color(colors):
                continue
            nums = [
                float(v)
                for m in ms[k + 1 : k + 4]
                for v in re.split(r"[ ,]+", m.group(2).strip())
            ]
            xs, ys = nums[0::2], nums[1::2]
            y = (min(ys) + max(ys)) / 2
            d = f"M{min(xs):.2f},{y:.2f} L{max(xs):.2f},{y:.2f}"
            replace[start + k + 1] = banded(d, colors[1], colors[2], max(ys) - min(ys))
            replace[start + k + 2] = []
            replace[start + k + 3] = []

    if not replace:
        return svg
    out = []
    for i, line in enumerate(lines):
        out.extend(replace.get(i, [line]))
    return "\n".join(out)
