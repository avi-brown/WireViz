// WireViz Layout Editor: runs `wireviz --edit --no-browser` for a YAML file
// and shows the editor page in a VS Code webview panel.
"use strict";
const vscode = require("vscode");
const cp = require("child_process");
const fs = require("fs");
const path = require("path");

const sessions = new Map(); // yaml path -> { panel, proc }
let output;
let extContext;  // for workspaceState (last opened harness)
let statusItem;  // status bar button, shown when the workspace has a harness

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

// ---- project detection -----------------------------------------------------
// A WireViz project dir: the active file's folder, or the nearest parent folder
// inside the workspace, that holds a YAML file with top-level WireViz sections.
const WIREVIZ_KEYS = /^(connectors|cables|connections):/m;

function isWirevizYaml(file) {
  if (!/\.ya?ml$/i.test(file) || /\.layout\.ya?ml$/i.test(file)) return false;
  try {
    const st = fs.statSync(file);
    if (!st.isFile() || st.size > 2_000_000) return false;
    return WIREVIZ_KEYS.test(fs.readFileSync(file, "utf8"));
  } catch { return false; }
}

function wirevizYamlsIn(dir) {
  try {
    return fs.readdirSync(dir).map((f) => path.join(dir, f)).filter(isWirevizYaml).sort();
  } catch { return []; }
}

function projectYamls(file) {
  const ws = vscode.workspace.getWorkspaceFolder(vscode.Uri.file(file));
  const stop = ws ? ws.uri.fsPath : path.parse(file).root;
  let dir = path.dirname(file);
  for (;;) {
    const ymls = wirevizYamlsIn(dir);
    if (ymls.length) return ymls;
    if (dir === stop || path.dirname(dir) === dir) return [];
    dir = path.dirname(dir);
  }
}

function activeFile() {
  const tab = vscode.window.tabGroups.activeTabGroup.activeTab;
  const input = tab && tab.input;
  if (input && input.uri && input.uri.scheme === "file") return input.uri.fsPath;
  if (input && input.modified && input.modified.scheme === "file") return input.modified.fsPath;
  const ed = vscode.window.activeTextEditor;
  return ed && ed.document.uri.scheme === "file" ? ed.document.uri.fsPath : undefined;
}

let lastProjectFile;  // last file seen inside a project (used from the editor's own tab)
function updateContext() {
  const file = activeFile();
  if (file) {
    const inProject = projectYamls(file).length > 0;
    if (inProject) lastProjectFile = file;
    vscode.commands.executeCommand("setContext", "wirevizLayout.inProject", inProject);
  }
  // no file (e.g. the layout editor tab itself): keep the previous state
}

// All WireViz harness YAML files in the workspace.
async function workspaceYamls() {
  const uris = await vscode.workspace.findFiles(
    "**/*.{yml,yaml}", "**/{node_modules,.git,.venv*}/**", 1000);
  return uris.map((u) => u.fsPath).filter(isWirevizYaml).sort();
}

async function pickYaml(ymls) {
  if (ymls.length <= 1) return ymls[0];
  const last = extContext.workspaceState.get("lastYaml");
  const ordered = ymls.includes(last) ? [last, ...ymls.filter((f) => f !== last)] : ymls;
  const root = (f) => {
    const ws = vscode.workspace.getWorkspaceFolder(vscode.Uri.file(f));
    return ws ? path.relative(ws.uri.fsPath, path.dirname(f)) || "." : path.dirname(f);
  };
  const pick = await vscode.window.showQuickPick(
    ordered.map((f) => ({ label: path.basename(path.dirname(f)) + "/" + path.basename(f),
                          description: root(f), file: f })),
    { placeHolder: "WireViz harness to open" });
  return pick && pick.file;
}

// The harness to use: the given YAML, else the project of the active (or last
// project) file, else one of the workspace harnesses.
async function targetFile(uri) {
  if (uri && uri.fsPath && isWirevizYaml(uri.fsPath)) return uri.fsPath;
  const file = (uri && uri.fsPath) || activeFile() || lastProjectFile;
  if (file && isWirevizYaml(file)) return file;
  const ymls = file ? projectYamls(file) : [];
  return pickYaml(ymls.length ? ymls : await workspaceYamls());
}

async function updateStatusItem() {
  if ((await workspaceYamls()).length) statusItem.show();
  else statusItem.hide();
}

// Show the editor alone in the window: maximize its editor group and hide the
// side bars and the panel. View > Appearance restores them (or Ctrl+B for the side bar).
async function maximize() {
  try {
    await vscode.commands.executeCommand("workbench.action.maximizeEditorHideSidebar");
  } catch (err) {
    output.appendLine(`[could not maximize the editor: ${err.message}]`);
  }
}

function run(cmd, args, cwd) {
  output.appendLine(`$ ${cmd} ${args.join(" ")}`);
  return cp.spawn(cmd, args, { cwd, env: { ...process.env, PYTHONUNBUFFERED: "1" } });
}

async function openEditor(uri) {
  const file = await targetFile(uri);
  if (!file) return vscode.window.showErrorMessage("WireViz: no harness YAML file found.");
  extContext.workspaceState.update("lastYaml", file);
  const existing = sessions.get(file);
  if (existing) {
    existing.panel.reveal(vscode.ViewColumn.Active);
    return maximize();
  }

  const doc = vscode.workspace.textDocuments.find((d) => d.uri.fsPath === file);
  if (doc && doc.isDirty) await doc.save();

  const name = path.basename(path.dirname(file)) + "/" + path.basename(file);
  const panel = vscode.window.createWebviewPanel(
    "wirevizLayout", `Layout: ${name}`, vscode.ViewColumn.Active,
    { enableScripts: true, retainContextWhenHidden: true });
  panel.iconPath = new vscode.ThemeIcon("circuit-board");
  await maximize();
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
  const file = await targetFile(uri);
  if (!file) return vscode.window.showErrorMessage("WireViz: no harness YAML file found.");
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
  extContext = context;
  output = vscode.window.createOutputChannel("WireViz");
  statusItem = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 100);
  statusItem.text = "$(circuit-board) WireViz layout";
  statusItem.tooltip = "Open the WireViz layout editor";
  statusItem.command = "wirevizLayout.open";
  const watcher = vscode.workspace.createFileSystemWatcher("**/*.{yml,yaml}");
  context.subscriptions.push(
    output,
    statusItem,
    watcher,
    watcher.onDidCreate(updateStatusItem),
    watcher.onDidDelete(updateStatusItem),
    watcher.onDidChange(updateStatusItem),
    vscode.workspace.onDidChangeWorkspaceFolders(updateStatusItem),
    vscode.commands.registerCommand("wirevizLayout.open", openEditor),
    vscode.commands.registerCommand("wirevizLayout.build", build),
    vscode.window.tabGroups.onDidChangeTabs(updateContext),
    vscode.window.onDidChangeActiveTextEditor(updateContext),
    vscode.workspace.onDidSaveTextDocument(updateContext),
    vscode.workspace.onDidCreateFiles(updateContext),
    vscode.workspace.onDidDeleteFiles(updateContext));
  updateContext();
  updateStatusItem();
}

function deactivate() {
  for (const { proc } of sessions.values()) if (proc.exitCode === null) proc.kill();
}

module.exports = { activate, deactivate };
