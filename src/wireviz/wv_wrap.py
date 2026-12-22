# -*- coding: utf-8 -*-
"""Wrap notes to the width of the block content.

A block (connector or cable) is as wide as its widest line. A long notes
line must not make a block wider than the rest of its content. wrap_notes()
lays the graph out once without notes to get the content width of each
block, measures each notes line with Graphviz in the same font, and wraps
the lines that are wider than the content at word boundaries.
"""

import json
import textwrap
from typing import Callable, Dict, List

from graphviz import Graph

MIN_CHARS = 16  # never wrap to fewer characters per line
MARGIN = 6.0  # points kept free between the text and the block frame


def _node_widths(graph: Graph) -> Dict[str, float]:
    """Node widths in points from a dot layout of graph."""
    data = json.loads(graph.pipe(format="json0", engine="dot"))
    return {
        o["name"]: float(o["width"]) * 72
        for o in data.get("objects", [])
        if "width" in o
    }


def _text_widths(lines: List[str], fontname: str) -> List[float]:
    """Width in points of each line as an HTML label in fontname."""
    g = Graph()
    g.attr("node", shape="plaintext", margin="0", width="0", height="0")
    g.attr("node", fontname=fontname)
    for i, line in enumerate(lines):
        g.node(f"t{i}", label=f"<{line}>")
    widths = _node_widths(g)
    return [widths[f"t{i}"] for i in range(len(lines))]


def wrap_notes(
    notes: Dict[str, str], content_graph: Callable[[], Graph], fontname: str
) -> Dict[str, str]:
    """Return notes (by node name) with lines wrapped to the content width.

    content_graph returns the graph without notes. Lines that contain HTML
    tags are not wrapped, so links stay intact.
    """
    lines = sorted(
        {
            line
            for text in notes.values()
            for line in text.split("\n")
            if line.strip() and "<" not in line
        }
    )
    if not lines:
        return dict(notes)
    widths = dict(zip(lines, _text_widths(lines, fontname)))
    content = _node_widths(content_graph())

    out = {}
    for name, text in notes.items():
        limit = content.get(name, 0) - MARGIN
        wrapped = []
        for line in text.split("\n"):
            width = widths.get(line)
            if width is None or width <= limit or limit <= 0:
                wrapped.append(line)
                continue
            char_width = width / len(line)
            chars = max(MIN_CHARS, int(limit / char_width))
            wrapped.extend(
                textwrap.wrap(
                    line, chars, break_long_words=False, break_on_hyphens=False
                )
                or [line]
            )
        out[name] = "\n".join(wrapped)
    return out
