# -*- coding: utf-8 -*-
"""Twisted pairs drawn inside the cable box.

Graphviz HTML labels can only draw rectangles. A twisted pair is therefore
rendered by Graphviz as two straight wire bars with a gap between them. Each
bar cell has an ID and a tooltip, so Graphviz writes it to the SVG as a
<g id="a_<ID>"> group. apply_twists() reads the bar coordinates from these
groups and draws the twist over the middle of the bars. The short straight
ends of the bars stay, so the wire edges still attach at the ports.

PNG output with twisted pairs is made from the post-processed SVG with
rsvg-convert. If rsvg-convert is not available, the Graphviz PNG (straight
bars) is used.
"""

import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import List, Optional

from wireviz.wv_stripe import banded, is_two_color

STUB = 8.0  # length of the straight bar ends, in SVG user units (pt)
HALF_TWIST = 3.5  # length of a half twist, relative to the bar center distance
GAP = 10  # height of the gap between the two bars of a pair, in pt


@dataclass
class TwistSpec:
    id_a: str  # cell ID of the first wire bar
    id_b: str  # cell ID of the second wire bar
    colors_a: List[str]  # bar colors, outer to outer, as drawn by Graphviz
    colors_b: List[str]
    bgcolor: str  # background of the cable box, hex


def _bar_box(svg: str, cell_id: str):
    """Return (match, x0, y0, x1, y1) of the bar group with the given cell ID."""
    m = re.search(
        rf'<g id="a_{re.escape(cell_id)}">.*?</g>\n?', svg, flags=re.DOTALL
    )
    if not m:
        return None
    nums = []
    for pts in re.findall(r'<polygon [^>]*points="([^"]*)"', m.group(0)):
        nums.extend(float(v) for v in re.split(r"[ ,]+", pts.strip()))
    if not nums:
        return None
    xs, ys = nums[0::2], nums[1::2]
    return m, min(xs), min(ys), max(xs), max(ys)


def _wire_strokes(d: str, colors: List[str], height: float) -> List[str]:
    """Return SVG paths that draw one wire along path d, like a Graphviz bar.

    colors is the bar color list: outer border, inner colors, outer border.
    The first inner color fills the wire. A different middle color is drawn
    as a center stripe (e.g. GNYE: green wire, yellow stripe).
    """
    width = max(height - 4, 1)  # 2 pt border at the top and the bottom
    if is_two_color(colors):  # banded, as in wv_stripe.py
        outline = f'<path d="{d}" fill="none" stroke="{colors[0]}" stroke-width="{height:.2f}"/>'
        return [outline] + banded(d, colors[1], colors[2], width)
    inner = colors[1:-1] or colors
    mid = inner[len(inner) // 2]
    strokes = [(colors[0], height), (inner[0], width)]
    if mid != inner[0]:
        strokes.append((mid, width / len(inner)))
    return [
        f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{w:.2f}"/>'
        for c, w in strokes
    ]


def _twist_svg(spec: TwistSpec, a, b) -> Optional[str]:
    _, ax0, ay0, ax1, ay1 = a
    _, bx0, by0, bx1, by1 = b
    x0 = max(ax0, bx0) + STUB
    x1 = min(ax1, bx1) - STUB
    ya = (ay0 + ay1) / 2
    yb = (by0 + by1) / 2
    dist = yb - ya
    if x1 - x0 < 2 * dist or dist <= 0:
        return None  # not enough space for a twist

    # Even number of half twists, so each wire ends on its own side.
    n = max(2, 2 * round((x1 - x0) / (2 * HALF_TWIST * dist)))
    step = (x1 - x0) / n

    def curve(j: int, start: float, end: float) -> str:
        """Half twist j as a cubic curve, without the move-to command."""
        s = x0 + j * step
        m = s + step / 2
        return f"C{m:.2f},{start:.2f} {m:.2f},{end:.2f} {s + step:.2f},{end:.2f}"

    def y_a(j: int):  # (start, end) of wire a in half twist j
        return (ya, yb) if j % 2 == 0 else (yb, ya)

    def y_b(j: int):
        return (yb, ya) if j % 2 == 0 else (ya, yb)

    path_a = f"M{x0:.2f},{ya:.2f} " + " ".join(curve(j, *y_a(j)) for j in range(n))
    path_b = f"M{x0:.2f},{yb:.2f} " + " ".join(curve(j, *y_b(j)) for j in range(n))
    # 0.5 pt overlap hides the antialiased edges of the covered bars.
    parts = [
        '<g class="twist">',
        f'<rect x="{x0:.2f}" y="{ay0 - 0.5:.2f}" width="{x1 - x0:.2f}" '
        f'height="{by1 - ay0 + 1:.2f}" fill="{spec.bgcolor}" stroke="none"/>',
    ]
    # Wire b is drawn over wire a. Then the half twists with wire a in front
    # are drawn again over the continuous paths, so no joints are visible.
    parts.extend(_wire_strokes(path_a, spec.colors_a, ay1 - ay0))
    parts.extend(_wire_strokes(path_b, spec.colors_b, by1 - by0))
    for j in range(0, n, 2):
        start, end = y_a(j)
        d = f"M{x0 + j * step:.2f},{start:.2f} {curve(j, start, end)}"
        parts.extend(_wire_strokes(d, spec.colors_a, ay1 - ay0))
    parts.append("</g>")
    return "\n".join(parts) + "\n"


def apply_twists(svg: str, specs: List[TwistSpec]) -> str:
    """Draw all twisted pairs into a Graphviz SVG. Unmatched pairs are skipped."""
    for spec in specs:
        a = _bar_box(svg, spec.id_a)
        b = _bar_box(svg, spec.id_b)
        if not a or not b:
            continue
        drawing = _twist_svg(spec, a, b)
        if not drawing:
            continue
        end = max(a[0].end(), b[0].end())  # after the later of the two bar groups
        svg = svg[:end] + drawing + svg[end:]
    return svg


def svg_to_png(svg: str) -> Optional[bytes]:
    """Convert SVG to PNG with rsvg-convert. Return None if not available."""
    return svg_convert(svg, "png")


def svg_to_pdf(svg: str) -> Optional[bytes]:
    """Convert SVG to vector PDF with rsvg-convert. Return None if not available."""
    return svg_convert(svg, "pdf")


def svg_convert(svg: str, fmt: str) -> Optional[bytes]:
    """Convert SVG to fmt (png, pdf) with rsvg-convert. Return None if not available."""
    exe = shutil.which("rsvg-convert")
    if not exe:
        return None
    result = subprocess.run(
        [exe, f"--format={fmt}"], input=svg.encode("utf-8"), capture_output=True
    )
    if result.returncode != 0:
        print(f"rsvg-convert failed: {result.stderr.decode(errors='replace')}")
        return None
    return result.stdout
