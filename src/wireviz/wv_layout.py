# -*- coding: utf-8 -*-
"""Saved block positions (layout sidecar file) and pinned rendering.

A layout file maps node names to positions in Graphviz points (y axis up),
as written by the interactive editor (wv_editor.py). When a layout is given:

1. The graph is laid out once with dot, as usual.
2. Each node listed in the layout is moved to its saved position.
3. Each edge with a moved end is redrawn as one cubic S-curve between its
   ports (see s_curve). Edges between unmoved nodes keep the dot spline.
4. The graph is rendered with `neato -n2`, which uses the given node and
   edge positions without a new layout.

The editor uses the same S-curve rule, so the browser view and the rendered
files match.
"""

import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml
from graphviz import Graph

Point = Tuple[float, float]

LAYOUT_HEADER = (
    "# Block positions saved by the WireViz editor (wireviz --edit).\n"
    "# Units: points, Graphviz coordinates (y axis up).\n"
    "# Delete this file to return to automatic layout.\n"
)

MIN_HANDLE = 40.0  # minimum horizontal length of a curve handle, in points


def layout_path_for(yaml_path: Path) -> Path:
    """harness.yml -> harness.layout.yml"""
    return Path(yaml_path).with_suffix(".layout.yml")


def load_layout(path: Path) -> Dict[str, Point]:
    path = Path(path)
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Layout file {path}: expected a mapping of node names")
    out = {}
    for name, pos in data.items():
        if (
            not isinstance(pos, (list, tuple))
            or len(pos) != 2
            or not all(isinstance(v, (int, float)) for v in pos)
        ):
            raise ValueError(f"Layout file {path}: bad position for {name}: {pos}")
        out[str(name)] = (float(pos[0]), float(pos[1]))
    return out


def save_layout(path: Path, positions: Dict[str, Point]) -> None:
    lines = [LAYOUT_HEADER]
    for name in sorted(positions):
        x, y = positions[name]
        lines.append(f"{json.dumps(name)}: [{x:.2f}, {y:.2f}]\n")
    Path(path).write_text("".join(lines), encoding="utf-8")


def port_side(port: Optional[str]) -> int:
    """Horizontal direction a wire leaves a port: +1 east, -1 west, 0 unknown."""
    if not port:
        return 0
    compass = port.rsplit(":", 1)[-1]
    if compass == "e":
        return 1
    if compass == "w":
        return -1
    return 0


def s_curve(p0: Point, side0: int, p3: Point, side3: int) -> List[Point]:
    """Cubic Bezier from p0 to p3 that leaves/enters each port horizontally.

    Keep in sync with sCurve() in the editor page (wv_editor.py).
    """
    dx = p3[0] - p0[0]
    if side0 == 0:
        side0 = 1 if dx >= 0 else -1
    if side3 == 0:
        side3 = -1 if dx >= 0 else 1
    k = max(MIN_HANDLE, abs(dx) / 2)
    return [
        p0,
        (p0[0] + side0 * k, p0[1]),
        (p3[0] + side3 * k, p3[1]),
        p3,
    ]


def _parse_point(s: str) -> Point:
    x, y = s.split(",")[:2]
    return (float(x), float(y))


def _parse_spline(pos: str) -> List[Point]:
    # Spline pos: optional "s,x,y" / "e,x,y" arrow points, then 3n+1 control points.
    return [_parse_point(t) for t in pos.split() if not t.startswith(("s,", "e,"))]


def _fmt_points(points: List[Point]) -> str:
    return " ".join(f"{x:.2f},{y:.2f}" for x, y in points)


def edge_id(i: int) -> str:
    return f"wve{i}"


class PinnedGraph(Graph):
    """Graph that tags each edge with a stable id (wve0, wve1, ... in creation order)
    and adds fixed `pos` attributes to nodes and edges found in node_pos/edge_pos.

    The id is needed because Graphviz JSON output does not list edges in creation
    order. It also appears as the id of each edge group in the SVG output.
    """

    def __init__(
        self,
        node_pos: Optional[Dict[str, Point]] = None,
        edge_pos: Optional[Dict[str, str]] = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self._node_pos = node_pos or {}
        self._edge_pos = edge_pos or {}
        self._edge_count = 0

    def node(self, name, label=None, _attributes=None, **attrs):
        if name in self._node_pos:
            x, y = self._node_pos[name]
            attrs["pos"] = f"{x:.2f},{y:.2f}!"
        super().node(name, label, _attributes, **attrs)

    def edge(self, tail_name, head_name, label=None, _attributes=None, **attrs):
        eid = edge_id(self._edge_count)
        self._edge_count += 1
        attrs["id"] = eid
        if eid in self._edge_pos:
            attrs["pos"] = self._edge_pos[eid]
        super().edge(tail_name, head_name, label, _attributes, **attrs)


def compute_pinned(
    dot_graph: Graph, layout: Dict[str, Point]
) -> Tuple[Dict[str, Point], Dict[str, str], Dict[str, dict]]:
    """Run dot on dot_graph (a PinnedGraph without positions) and return
    (node positions, edge pos strings by edge id, edge info by edge id).

    Edge info: {"tail": name, "head": name, "tail_side": int, "head_side": int},
    used by the editor to redraw wires.
    """
    data = json.loads(dot_graph.pipe(format="json0", engine="dot"))
    objects = data.get("objects", [])
    names = {o["_gvid"]: o["name"] for o in objects}

    node_pos: Dict[str, Point] = {}
    delta: Dict[str, Point] = {}
    for o in objects:
        if "pos" not in o:  # subgraph/cluster entries have no pos
            continue
        name = o["name"]
        dot_pos = _parse_point(o["pos"])
        new_pos = layout.get(name, dot_pos)
        node_pos[name] = new_pos
        delta[name] = (new_pos[0] - dot_pos[0], new_pos[1] - dot_pos[1])

    edge_pos: Dict[str, str] = {}
    edge_info: Dict[str, dict] = {}
    for e in data.get("edges", []):
        eid = e["id"]
        tail, head = names[e["tail"]], names[e["head"]]
        edge_info[eid] = {
            "tail": tail,
            "head": head,
            "tail_side": port_side(e.get("tailport")),
            "head_side": port_side(e.get("headport")),
        }
        points = _parse_spline(e["pos"])
        dt, dh = delta.get(tail, (0.0, 0.0)), delta.get(head, (0.0, 0.0))
        if dt == (0.0, 0.0) and dh == (0.0, 0.0):
            edge_pos[eid] = _fmt_points(points)
            continue
        p0 = (points[0][0] + dt[0], points[0][1] + dt[1])
        p3 = (points[-1][0] + dh[0], points[-1][1] + dh[1])
        curve = s_curve(
            p0, edge_info[eid]["tail_side"], p3, edge_info[eid]["head_side"]
        )
        edge_pos[eid] = _fmt_points(curve)
    return node_pos, edge_pos, edge_info
