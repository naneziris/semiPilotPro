"use strict";
const vscode = require("vscode");
const path = require("path");
const fs = require("fs");
const crypto = require("crypto");
const status = require("./status");
const demo = require("./demo");

const VIEW = "semipilotOffice.view";

function html(webview, media) {
  const uri = (f) => webview.asWebviewUri(vscode.Uri.joinPath(media, f));
  const nonce = crypto.randomBytes(16).toString("base64");
  return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${webview.cspSource}; script-src 'nonce-${nonce}';">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="${uri("office.css")}">
<title>semiPilot Office</title>
</head>
<body>
<header id="bar"></header>
<main id="office"></main>
<section id="changes"></section>
<script nonce="${nonce}" src="${uri("office.js")}"></script>
</body>
</html>`;
}

class Office {
  constructor(context) {
    this.media = vscode.Uri.joinPath(context.extensionUri, "media");
    this.pages = new Set();
    this.view = null;
    this.tab = null;
    this.demoFrom = 0;
    this.sent = "";
    this.known = null; // pid of the build that was seen last; null = not looked yet
    this.checked = new Map(); // folder -> is its worker alive
    this.stopped = false;
    this.tick();
  }

  // -------------------------------------------------------------- the two places it can be shown
  resolveWebviewView(view) {
    this.view = view;
    this.attach(view.webview, view);
    view.onDidDispose(() => { this.view = null; });
  }

  openTab() {
    if (this.tab) return this.tab.reveal();
    this.tab = vscode.window.createWebviewPanel("semipilotOffice.tab", "semiPilot Office", vscode.ViewColumn.Beside, {});
    this.attach(this.tab.webview, this.tab);
    this.tab.onDidDispose(() => { this.tab = null; });
  }

  attach(webview, owner) {
    webview.options = { enableScripts: true, localResourceRoots: [this.media] };
    webview.onDidReceiveMessage((m) => {
      if (m && m.type === "ready") { this.sent = ""; this.refresh(); }
      if (m && m.type === "open" && this.url) vscode.env.openExternal(vscode.Uri.parse(this.url));
    });
    webview.html = html(webview, this.media);
    this.pages.add(webview);
    owner.onDidDispose(() => this.pages.delete(webview));
  }

  // -------------------------------------------------------------- reading
  /** Every semiPilot project in this window, with the second copies semiPilot made of it: [{ dir, name }]. */
  projects() {
    const found = new Map();
    for (const f of vscode.workspace.workspaceFolders || []) {
      if (f.uri.scheme !== "file") continue;
      const dirs = [f.uri.fsPath];
      try {
        for (const d of fs.readdirSync(f.uri.fsPath, { withFileTypes: true }))
          if (d.isDirectory() && !d.name.startsWith(".") && d.name !== "node_modules") dirs.push(path.join(f.uri.fsPath, d.name));
      } catch { /* not readable: skip */ }
      for (const dir of dirs) {
        if (!fs.existsSync(path.join(dir, ".semipilot", "config.yaml"))) continue;
        for (const d of [dir, ...status.copies(dir).map((c) => c.dir)])
          if (!found.has(d)) found.set(d, { dir: d, name: path.basename(d) });
      }
    }
    return [...found.values()];
  }

  async alive(root) {
    const pid = status.workerPid(root), c = this.checked.get(root);
    if (!pid) return false;
    if (c && c.pid === pid && Date.now() - c.at <= 5000) return c.ok;
    const now = { pid, at: Date.now(), ok: await status.isWorker(pid) };
    this.checked.set(root, now);
    return now.ok;
  }

  /** All of them, the one to show first: what needs you, then what works, then what was touched last. */
  async all() {
    const out = [];
    for (const p of this.projects()) {
      let at = 0;
      try { at = fs.statSync(path.join(p.dir, ".semipilot", "runs", "chat", "state.json")).mtimeMs; } catch { /* no build yet */ }
      out.push({ ...p, at, s: status.read(p.dir, await this.alive(p.dir)) });
    }
    const first = (x) => (x.s.mode === "asking" ? 0 : x.s.mode === "working" ? 1 : 2);
    return out.sort((a, b) => first(a) - first(b) || b.at - a.at);
  }

  async refresh() {
    let s;
    if (this.demoFrom) s = demo.at(Date.now() - this.demoFrom);
    else {
      const [top, ...rest] = await this.all();
      s = top ? { ...top.s, project: top.name, others: rest.filter((x) => x.s.mode !== "idle").map((x) => ({ project: x.name, title: x.s.title,
            mode: x.s.mode, note: x.s.note || (x.s.active ? x.s.active.bubble : "") })) }
        : { mode: "none", title: "", active: null, since: 0, changes: [], cost: 0, url: "", pid: 0,
            note: "No semiPilot project in this window. Open one, or start the demo with the play button above." };
      this.follow(s.pid);
    }
    this.url = s.url;
    const need = s.demo ? 0 : [s, ...(s.others || [])].filter((x) => x.mode === "asking").length;
    if (this.view) this.view.badge = need ? { value: need, tooltip: "semiPilot needs you" } : undefined;
    const { since, ...rest } = s;
    const text = JSON.stringify([rest, this.demoFrom ? Math.round(since / 1000) : since]);
    if (text === this.sent) return;
    this.sent = text;
    for (const w of this.pages) w.postMessage(s);
  }

  /** A build started: show the office, without taking the cursor. Not for one that ran already when the window opened. */
  follow(pid) {
    const before = this.known;
    this.known = pid || (before === null ? 0 : before);
    if (!pid || before === null || pid === before) return;
    const wanted = vscode.workspace.getConfiguration("semipilotOffice").get("openWhenABuildStarts", true);
    if (!wanted || this.tab) return;
    if (this.view) this.view.show(true);
    else this.openQuietly();
  }

  openQuietly() {
    // The side bar view does not exist until it is opened once, so it is opened by its own command.
    vscode.commands.executeCommand(`${VIEW}.focus`, { preserveFocus: true });
  }

  async tick() {
    if (this.stopped) return;
    try { await this.refresh(); } catch (e) { console.error("semiPilot Office:", e); } // a picture must never disturb anybody
    const seen = this.tab ? this.tab.visible : this.view && this.view.visible;
    if (!this.stopped) this.timer = setTimeout(() => this.tick(), seen ? 1000 : 4000);
  }

  toggleDemo() {
    this.demoFrom = this.demoFrom ? 0 : Date.now();
    this.sent = "";
    this.refresh();
    if (!this.view && !this.tab) vscode.commands.executeCommand(`${VIEW}.focus`);
  }

  dispose() {
    this.stopped = true;
    clearTimeout(this.timer);
  }
}

function activate(context) {
  const office = new Office(context);
  context.subscriptions.push(
    office,
    vscode.window.registerWebviewViewProvider(VIEW, office, { webviewOptions: { retainContextWhenHidden: false } }),
    vscode.commands.registerCommand("semipilotOffice.show", () => vscode.commands.executeCommand(`${VIEW}.focus`)),
    vscode.commands.registerCommand("semipilotOffice.openTab", () => office.openTab()),
    vscode.commands.registerCommand("semipilotOffice.demo", () => office.toggleDemo()),
  );
  return office;
}

module.exports = { activate, deactivate() {}, Office };
