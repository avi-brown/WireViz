# -*- coding: utf-8 -*-
"""Interactive layout editor: `wireviz --edit harness.yml`.

Serves the diagram on http://127.0.0.1:<port>/ . Blocks (connectors, cables)
can be dragged; attached wires are redrawn while dragging. Ctrl + mouse wheel
zooms about the pointer; the mouse wheels scroll. Right-drag moves the view.
Save writes all
block positions to the layout sidecar file (harness.layout.yml, see
wv_layout.py) and rebuilds the output files.

Endpoints:
    GET  /         editor page (YAML and layout file are read again on each load)
    POST /save     body: {"positions": {name: [x, y]}}; writes layout, rebuilds outputs
    POST /auto     deletes the layout file (automatic layout); rebuilds outputs
"""

import html
import json
import os
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, List

import wireviz.wireviz as wv
from wireviz.wv_helper import file_read_text
from wireviz.wv_layout import MIN_HANDLE, save_layout


class EditorSession:
    def __init__(
        self,
        yaml_file: Path,
        layout_file: Path,
        prepend_input: str,
        image_paths: List[Path],
        build_outputs: Callable[[], None],
    ):
        self.yaml_file = Path(yaml_file)
        self.layout_file = Path(layout_file)
        self.prepend_input = prepend_input
        self.image_paths = image_paths
        self.build_outputs = build_outputs

    def load(self):
        """Parse YAML + layout. Return (svg, node positions, edge info)."""
        yaml_input = self.prepend_input + file_read_text(self.yaml_file)
        harness = wv.parse(
            yaml_input,
            return_types="harness",
            image_paths=list(self.image_paths),
            layout_file=self.layout_file,
        )
        if harness.layout is None:
            harness.layout = {}  # pinned mode, so positions are known to the page
        svg = harness.svg
        return svg, harness.node_positions, harness.edge_info

    def page(self) -> str:
        svg, positions, edges = self.load()
        svg = svg[svg.index("<svg") :]  # drop XML prolog and DOCTYPE
        data = {
            "positions": positions,
            "edges": edges,
            "minHandle": MIN_HANDLE,
            "layoutExists": self.layout_file.exists(),
        }
        return (
            PAGE.replace("@@TITLE@@", html.escape(self.yaml_file.name))
            .replace("@@LAYOUT@@", html.escape(self.layout_file.name))
            .replace("@@DATA@@", json.dumps(data).replace("</", "<\\/"))
            .replace("@@SVG@@", svg)
        )

    def save(self, positions: dict) -> None:
        clean = {}
        for name, pos in positions.items():
            if (
                not isinstance(pos, list)
                or len(pos) != 2
                or not all(isinstance(v, (int, float)) for v in pos)
            ):
                raise ValueError(f"bad position for {name}: {pos}")
            clean[str(name)] = (float(pos[0]), float(pos[1]))
        save_layout(self.layout_file, clean)
        self.build_outputs()

    def auto(self) -> None:
        if self.layout_file.exists():
            self.layout_file.unlink()
        self.build_outputs()


def serve(session: EditorSession, port: int = 0, open_browser: bool = True) -> None:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # keep the console quiet
            pass

        def _send(self, code: int, body: str, ctype: str) -> None:
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path not in ("/", "/index.html"):
                self._send(404, "not found", "text/plain")
                return
            try:
                self._send(200, session.page(), "text/html; charset=utf-8")
            except Exception:
                err = html.escape(traceback.format_exc())
                self._send(
                    500,
                    f"<h3>WireViz error</h3><pre>{err}</pre>"
                    "<p>Fix the YAML and reload this page.</p>",
                    "text/html; charset=utf-8",
                )

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length) or b"{}")
                if self.path == "/save":
                    session.save(body.get("positions", {}))
                elif self.path == "/auto":
                    session.auto()
                else:
                    self._send(404, "not found", "text/plain")
                    return
                self._send(200, json.dumps({"ok": True}), "application/json")
            except Exception as e:
                traceback.print_exc()
                self._send(
                    500, json.dumps({"ok": False, "error": str(e)}), "application/json"
                )

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Editor:       {url}")
    print(f"Layout file:  {session.layout_file}")
    print("Press Ctrl+C to stop.")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()


PAGE = r"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>WireViz editor: @@TITLE@@</title>
<style>
  body { margin: 0; font-family: monospace; background: #e8e8e8; }
  #bar { position: fixed; top: 0; left: 0; right: 0; height: 38px; z-index: 2;
         display: flex; gap: 8px; align-items: center; padding: 0 10px;
         background: #fff; border-bottom: 1px solid #999; }
  #bar button { font-family: monospace; }
  #status { margin-left: 8px; color: #444; }
  #status.dirty { color: #b00; }
  #wrap { position: absolute; top: 39px; left: 0; right: 0; bottom: 0; overflow: auto; }
  #wrap > svg { display: block; background: #fff; margin: 10px; }
  #wrap.panning, #wrap.panning * { cursor: grabbing !important; }
  g.node { cursor: move; }
  g.node.drag { opacity: 0.8; }
</style>
</head>
<body>
<div id="bar">
  <button id="save" title="Write @@LAYOUT@@ and rebuild outputs (Ctrl+S)">Save</button>
  <button id="discard" title="Reload the last saved layout">Discard changes</button>
  <button id="auto" title="Delete @@LAYOUT@@ and use automatic layout">Automatic layout</button>
  <span title="Ctrl + mouse wheel: zoom. Mouse wheels: scroll. Right-drag: move the view.">zoom</span><button id="zout">-</button><button id="zfit">fit</button><button id="zin">+</button>
  <span id="status"></span>
</div>
<div id="wrap">@@SVG@@</div>
<script>
"use strict";
const DATA = @@DATA@@;
const svg = document.querySelector("#wrap > svg");
const graph = svg.querySelector("g.graph");
const statusEl = document.getElementById("status");

// Free space around the drawing, so blocks can be dragged past its edges.
// The saved drawing is sized to its content again by Graphviz.
const MARGIN = 400;
const vb0 = svg.viewBox.baseVal;
const [vx, vy, vw, vh] = [vb0.x, vb0.y, vb0.width, vb0.height];
svg.setAttribute("viewBox", `${vx - MARGIN} ${vy - MARGIN} ${vw + 2 * MARGIN} ${vh + 2 * MARGIN}`);
const baseW = vw + 2 * MARGIN, baseH = vh + 2 * MARGIN;

let dirty = false;
function setStatus(text, isDirty) {
  statusEl.textContent = text;
  statusEl.className = isDirty ? "dirty" : "";
}
function markDirty() { dirty = true; setStatus("unsaved changes", true); }
setStatus(DATA.layoutExists ? "layout: @@LAYOUT@@" : "layout: automatic (no @@LAYOUT@@)", false);

// ---- nodes ---------------------------------------------------------------
const nodes = {};   // name -> {g, dx, dy}   (dx, dy in SVG user units, y down)
for (const g of graph.querySelectorAll("g.node")) {
  const name = g.querySelector("title").textContent;
  if (name in DATA.positions) nodes[name] = { g, dx: 0, dy: 0 };
}

// ---- edges ---------------------------------------------------------------
// Each wire edge is a <g class="edge" id="wveN"> with one <path> per color strand.
const edgesByNode = {};
const edges = [];
for (const [id, info] of Object.entries(DATA.edges)) {
  const g = document.getElementById(id);
  if (!g) continue;
  const paths = [];
  for (const p of g.querySelectorAll("path")) {
    const d = p.getAttribute("d");
    const nums = d.match(/-?\d*\.?\d+(?:e-?\d+)?/gi).map(Number);
    paths.push({ el: p, d, start: [nums[0], nums[1]],
                 end: [nums[nums.length - 2], nums[nums.length - 1]] });
  }
  const e = { info, paths };
  edges.push(e);
  for (const n of [info.tail, info.head]) (edgesByNode[n] ||= []).push(e);
}

// Same rule as s_curve() in wv_layout.py: leave/enter ports horizontally.
function sCurve(p0, side0, p3, side3) {
  const dx = p3[0] - p0[0];
  if (side0 === 0) side0 = dx >= 0 ? 1 : -1;
  if (side3 === 0) side3 = dx >= 0 ? -1 : 1;
  const k = Math.max(DATA.minHandle, Math.abs(dx) / 2);
  return `M${p0[0]},${p0[1]}C${p0[0] + side0 * k},${p0[1]} ` +
         `${p3[0] + side3 * k},${p3[1]} ${p3[0]},${p3[1]}`;
}

function redrawEdge(e) {
  const t = nodes[e.info.tail] || { dx: 0, dy: 0 };
  const h = nodes[e.info.head] || { dx: 0, dy: 0 };
  const moved = t.dx || t.dy || h.dx || h.dy;
  for (const p of e.paths) {
    if (!moved) { p.el.setAttribute("d", p.d); continue; }
    p.el.setAttribute("d", sCurve(
      [p.start[0] + t.dx, p.start[1] + t.dy], e.info.tail_side,
      [p.end[0] + h.dx, p.end[1] + h.dy], e.info.head_side));
  }
}

// ---- dragging ------------------------------------------------------------
function toGraph(evt) {
  const pt = svg.createSVGPoint();
  pt.x = evt.clientX; pt.y = evt.clientY;
  return pt.matrixTransform(graph.getScreenCTM().inverse());
}

let drag = null;
for (const [name, n] of Object.entries(nodes)) {
  n.g.addEventListener("pointerdown", (evt) => {
    if (evt.button !== 0) return;
    evt.preventDefault();
    const p = toGraph(evt);
    drag = { name, n, x0: p.x, y0: p.y, dx0: n.dx, dy0: n.dy };
    n.g.classList.add("drag");
    n.g.setPointerCapture(evt.pointerId);
  });
  n.g.addEventListener("pointermove", (evt) => {
    if (!drag || drag.n !== n) return;
    const p = toGraph(evt);
    n.dx = drag.dx0 + (p.x - drag.x0);
    n.dy = drag.dy0 + (p.y - drag.y0);
    n.g.setAttribute("transform", `translate(${n.dx},${n.dy})`);
    for (const e of edgesByNode[name] || []) redrawEdge(e);
  });
  const end = (evt) => {
    if (!drag || drag.n !== n) return;
    n.g.classList.remove("drag");
    if (n.dx !== drag.dx0 || n.dy !== drag.dy0) markDirty();
    drag = null;
  };
  n.g.addEventListener("pointerup", end);
  n.g.addEventListener("pointercancel", end);
}

// ---- zoom ----------------------------------------------------------------
let zoom = 1;
function setZoom(z) {
  zoom = Math.min(4, Math.max(0.1, z));
  svg.setAttribute("width", `${baseW * zoom}px`);
  svg.setAttribute("height", `${baseH * zoom}px`);
}
document.getElementById("zin").onclick = () => setZoom(zoom * 1.25);
document.getElementById("zout").onclick = () => setZoom(zoom / 1.25);
document.getElementById("zfit").onclick = () => {
  const wrap = document.getElementById("wrap");
  setZoom(Math.min((wrap.clientWidth - 20) / baseW, (wrap.clientHeight - 20) / baseH));
};
document.getElementById("zfit").onclick();

// Ctrl + mouse wheel zooms about the pointer. Without Ctrl, the wheels
// scroll as usual (browser default).
const wrapEl = document.getElementById("wrap");
wrapEl.addEventListener("wheel", (evt) => {
  if (!evt.ctrlKey) return;
  evt.preventDefault();
  const dy = evt.deltaMode === 1 ? evt.deltaY * 33 : evt.deltaY;  // lines -> pixels
  const r = svg.getBoundingClientRect(), w = wrapEl.getBoundingClientRect();
  // Pointer position on the drawing, at zoom 1, and the drawing origin in scroll coordinates.
  const fx = (evt.clientX - r.left) / zoom, fy = (evt.clientY - r.top) / zoom;
  const left0 = r.left - w.left + wrapEl.scrollLeft, top0 = r.top - w.top + wrapEl.scrollTop;
  setZoom(zoom * Math.exp(-dy * 0.0015));
  wrapEl.scrollLeft = left0 + fx * zoom - (evt.clientX - w.left);
  wrapEl.scrollTop = top0 + fy * zoom - (evt.clientY - w.top);
}, { passive: false });

// Right-drag moves the view (scrolls), anywhere in the drawing area.
let pan = null;
wrapEl.addEventListener("pointerdown", (evt) => {
  if (evt.button !== 2) return;
  evt.preventDefault(); evt.stopPropagation();
  pan = { x: evt.clientX, y: evt.clientY, left: wrapEl.scrollLeft, top: wrapEl.scrollTop };
  wrapEl.classList.add("panning");
  wrapEl.setPointerCapture(evt.pointerId);
}, true);
wrapEl.addEventListener("pointermove", (evt) => {
  if (!pan) return;
  wrapEl.scrollLeft = pan.left - (evt.clientX - pan.x);
  wrapEl.scrollTop = pan.top - (evt.clientY - pan.y);
});
const endPan = () => { pan = null; wrapEl.classList.remove("panning"); };
wrapEl.addEventListener("pointerup", endPan);
wrapEl.addEventListener("pointercancel", endPan);
wrapEl.addEventListener("contextmenu", (evt) => evt.preventDefault());

// ---- save / discard / auto -----------------------------------------------
async function post(url, body) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
                               body: JSON.stringify(body || {}) });
  const j = await r.json().catch(() => ({ ok: false, error: `HTTP ${r.status}` }));
  if (!j.ok) throw new Error(j.error || "failed");
}

async function save() {
  const positions = {};
  for (const [name, n] of Object.entries(nodes)) {
    const [x, y] = DATA.positions[name];
    positions[name] = [x + n.dx, y - n.dy];   // Graphviz y axis points up
  }
  setStatus("saving and rebuilding...", true);
  try {
    await post("/save", { positions });
    dirty = false;
    location.reload();
  } catch (err) { setStatus("save failed: " + err.message, true); }
}
document.getElementById("save").onclick = save;
document.addEventListener("keydown", (evt) => {
  if ((evt.ctrlKey || evt.metaKey) && evt.key === "s") { evt.preventDefault(); save(); }
});
// Two-click confirmation (confirm() dialogs are blocked inside VS Code webviews).
function confirmClick(btn, question, action) {
  const label = btn.textContent;
  let armed = null;
  btn.onclick = () => {
    if (!armed) {
      btn.textContent = question;
      armed = setTimeout(() => { btn.textContent = label; armed = null; }, 3000);
      return;
    }
    clearTimeout(armed); armed = null; btn.textContent = label;
    action();
  };
}
document.getElementById("discard").onclick = () => { dirty = false; location.reload(); };
const discardBtn = document.getElementById("discard");
const discardPlain = discardBtn.onclick;
confirmClick(discardBtn, "Click again to discard", () => { dirty = false; location.reload(); });
const discardConfirm = discardBtn.onclick;
discardBtn.onclick = () => (dirty ? discardConfirm() : discardPlain());
confirmClick(document.getElementById("auto"), "Click again: delete layout", async () => {
  setStatus("rebuilding...", true);
  try { await post("/auto"); dirty = false; location.reload(); }
  catch (err) { setStatus("failed: " + err.message, true); }
});
window.addEventListener("beforeunload", (evt) => { if (dirty) { evt.preventDefault(); evt.returnValue = ""; } });
</script>
</body>
</html>
"""
