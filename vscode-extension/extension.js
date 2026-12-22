// WireViz Layout Editor: runs `wireviz --edit --no-browser` for a YAML file
// and shows the editor page in a VS Code webview panel.
"use strict";
const vscode = require("vscode");
const cp = require("child_process");
const fs = require("fs");
const path = require("path");

const sessions = new Map(); // yaml path -> { panel, proc }
let output;

function findCommand(yamlPath) {
  const configured = vscode.workspace.getConfiguration("wirevizLayout").get("command");
  if (configured) return configured;
  let dir = path.dirname(yamlPath);
  for (;;) {
    const candidate = path.join(dir, "wireviz.sh");
    if (fs.existsSync(candidate)) return candidate;
    const parent = path.dirname(dir);
    if (parent === dir) return "wireviz";
    dir = parent;
  }
}

function baseArgs() {
  const after = vscode.workspace.getConfiguration("wirevizLayout").get("afterBuild");
  return after ? ["--after-build", after] : [];
}

function targetFile(uri) {
  if (uri && uri.fsPath) return uri.fsPath;
  const ed = vscode.window.activeTextEditor;
  return ed ? ed.document.uri.fsPath : undefined;
}

function run(cmd, args, cwd) {
  output.appendLine(`$ ${cmd} ${args.join(" ")}`);
  return cp.spawn(cmd, args, { cwd, env: { ...process.env, PYTHONUNBUFFERED: "1" } });
}

async function openEditor(uri) {
  const file = targetFile(uri);
  if (!file) return vscode.window.showErrorMessage("WireViz: open a harness YAML file first.");
  const existing = sessions.get(file);
  if (existing) return existing.panel.reveal();

  const doc = vscode.workspace.textDocuments.find((d) => d.uri.fsPath === file);
  if (doc && doc.isDirty) await doc.save();

  const name = path.basename(path.dirname(file)) + "/" + path.basename(file);
  const panel = vscode.window.createWebviewPanel(
    "wirevizLayout", `Layout: ${name}`, vscode.ViewColumn.Active,
    { enableScripts: true, retainContextWhenHidden: true });
  panel.iconPath = new vscode.ThemeIcon("circuit-board");
  panel.webview.html = page(`<p>Starting WireViz editor for ${escapeHtml(name)}...</p>`);

  const proc = run(findCommand(file),
    ["--edit", "--no-browser", "--port", "0", ...baseArgs(), file], path.dirname(file));
  sessions.set(file, { panel, proc });

  let buf = "";
  let started = false;
  const onData = async (chunk) => {
    const text = chunk.toString();
    output.append(text);
    if (started) return;
    buf += text;
    const m = buf.match(/Editor:\s+(http:\/\/127\.0\.0\.1:\d+\/)/);
    if (!m) return;
    started = true;
    const ext = await vscode.env.asExternalUri(vscode.Uri.parse(m[1]));
    panel.webview.html = page(
      `<iframe src="${ext.toString(true)}" style="position:fixed;inset:0;width:100%;height:100%;border:0;background:#fff"></iframe>`,
      ext.toString(true));
  };
  proc.stdout.on("data", onData);
  proc.stderr.on("data", onData);
  proc.on("error", (err) => {
    vscode.window.showErrorMessage(`WireViz: could not start ${findCommand(file)}: ${err.message}`);
  });
  proc.on("exit", (code) => {
    output.appendLine(`[wireviz editor exited with code ${code}]`);
    if (!started && sessions.has(file)) {
      panel.webview.html = page(`<p>WireViz editor stopped (code ${code}). See Output: WireViz.</p>`);
      output.show(true);
    }
  });
  panel.onDidDispose(() => {
    sessions.delete(file);
    if (proc.exitCode === null) proc.kill();
  });
}

async function build(uri) {
  const file = targetFile(uri);
  if (!file) return vscode.window.showErrorMessage("WireViz: open a harness YAML file first.");
  const doc = vscode.workspace.textDocuments.find((d) => d.uri.fsPath === file);
  if (doc && doc.isDirty) await doc.save();
  await vscode.window.withProgress(
    { location: vscode.ProgressLocation.Notification, title: `WireViz: building ${path.basename(file)}` },
    () => new Promise((resolve) => {
      const proc = run(findCommand(file), [...baseArgs(), file], path.dirname(file));
      proc.stdout.on("data", (d) => output.append(d.toString()));
      proc.stderr.on("data", (d) => output.append(d.toString()));
      proc.on("error", (err) => { vscode.window.showErrorMessage(`WireViz: ${err.message}`); resolve(); });
      proc.on("exit", (code) => {
        if (code === 0) vscode.window.setStatusBarMessage("WireViz: build done", 4000);
        else { vscode.window.showErrorMessage(`WireViz: build failed (code ${code}). See Output: WireViz.`); output.show(true); }
        resolve();
      });
    }));
}

function escapeHtml(s) {
  return s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}

function page(body, frameSrc) {
  const frame = frameSrc ? new URL(frameSrc).origin : "'none'";
  return `<!DOCTYPE html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; frame-src ${frame};">
</head><body style="margin:0;font-family:var(--vscode-font-family)">${body}</body></html>`;
}

function activate(context) {
  output = vscode.window.createOutputChannel("WireViz");
  context.subscriptions.push(
    output,
    vscode.commands.registerCommand("wirevizLayout.open", openEditor),
    vscode.commands.registerCommand("wirevizLayout.build", build));
}

function deactivate() {
  for (const { proc } of sessions.values()) if (proc.exitCode === null) proc.kill();
}

module.exports = { activate, deactivate };
