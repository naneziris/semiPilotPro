// The part that talks to VS Code, against a stand-in for its API.
"use strict";
const test = require("node:test");
const assert = require("node:assert");
const Module = require("module");
const fs = require("fs"), os = require("os"), path = require("path");

const ran = [], commands = {};
const vscode = {
  Uri: { joinPath: (u, ...p) => ({ fsPath: path.join(u.fsPath, ...p), toString() { return this.fsPath; } }), parse: (s) => s },
  ViewColumn: { Beside: -2 },
  workspace: { workspaceFolders: [], getConfiguration: () => ({ get: (_, d) => d }) },
  window: { registerWebviewViewProvider: () => ({ dispose() {} }) },
  commands: { registerCommand: (n, f) => { commands[n] = f; return { dispose() {} }; }, executeCommand: (...a) => ran.push(a) },
  env: { openExternal: (u) => ran.push(["open", u]) },
};
const load = Module._load;
Module._load = (n, ...r) => (n === "vscode" ? vscode : load(n, ...r));
const { activate } = require("../extension");

const page = () => {
  const w = { sent: [], cspSource: "csp:", asWebviewUri: (u) => u, postMessage: (m) => w.sent.push(m), onDidReceiveMessage: (f) => { w.say = f; } };
  return { webview: w, visible: true, onDidDispose() {}, show: (keep) => ran.push(["show", keep]) };
};

test("shows a build, follows a new one, and opens only its own link", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "office-ext-"));
  fs.mkdirSync(path.join(root, ".semipilot/runs/chat"), { recursive: true });
  fs.writeFileSync(path.join(root, ".semipilot/config.yaml"), "");
  vscode.workspace.workspaceFolders = [{ uri: { scheme: "file", fsPath: root } }];
  const office = activate({ extensionUri: { fsPath: path.join(__dirname, "..") }, subscriptions: [] });
  try {
    const view = page();
    office.resolveWebviewView(view);
    assert.match(view.webview.html, /default-src 'none'/);
    await office.refresh();
    assert.equal(view.webview.sent.at(-1).mode, "idle");

    office.alive = async () => true;
    const state = (d) => fs.writeFileSync(path.join(root, ".semipilot/runs/chat/state.json"), JSON.stringify({ pid: 5, since: 1, done: null, ...d }));
    state({ doing: "planning · planner · opus" });
    await office.refresh();
    assert.equal(view.webview.sent.at(-1).active.role, "planner");
    assert.deepStrictEqual(ran.filter((r) => r[0] === "show"), [["show", true]]);          // shown, and the cursor stays
    const n = view.webview.sent.length;
    await office.refresh();
    assert.equal(view.webview.sent.length, n);                                             // nothing new: nothing sent
    assert.equal(ran.filter((r) => r[0] === "show").length, 1);

    state({ asked: { kind: "question", question: "Which?" } });
    await office.refresh();
    assert.equal(view.badge.value, 1);
    view.webview.say({ type: "open", url: "https://evil.example" });
    assert.ok(!ran.some((r) => r[0] === "open"));

    commands["semipilotOffice.demo"]();
    await office.refresh();
    assert.equal(view.webview.sent.at(-1).demo, true);
  } finally { office.dispose(); }
});
