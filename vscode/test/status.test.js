"use strict";
const test = require("node:test");
const assert = require("node:assert");
const fs = require("fs"), os = require("os"), path = require("path");
const { copies, read, parseDoing, isWorker, workerPid } = require("../status");
const demo = require("../demo");

function project(files) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "office-"));
  for (const [f, d] of Object.entries(files)) {
    fs.mkdirSync(path.dirname(path.join(root, f)), { recursive: true });
    fs.writeFileSync(path.join(root, f), typeof d === "string" ? d : JSON.stringify(d));
  }
  return root;
}
const STATE = ".semipilot/runs/chat/state.json", STAGE = ".semipilot/runs/stage-log.json";
const stage = (over = {}) => ({ id: "log", title: "Log", status: "building", round: 1, branch: "stage/log", cost: 1.5, mr: {},
  changes: [{ id: "add-log", title: "Log a set", status: "building", round: 1 }, { id: "add-fb", title: "Feedback", status: "drafted", round: 1 }], ...over });
const PROGRESS = { "openspec/changes/add-log/semipilot/implementation-progress.json":
  { tasks: [{ id: "T1", title: "Table", status: "done" }, { id: "T2", title: "Form", status: "pending" }] } };

test("a build: who works, on which task", () => {
  const s = read(project({ [STATE]: { pid: 7, since: 100, doing: "writing the code · implementer · sonnet · T2, attempt 2", asked: null, done: null },
    [STAGE]: stage(), ...PROGRESS }), true);
  assert.deepStrictEqual(s.active, { role: "builder", bubble: "Writing the code: Form", model: "sonnet", attempt: 2 });
  assert.deepStrictEqual([s.mode, s.since, s.cost, s.pid, s.changes[0].tasks.length], ["working", 100000, 1.5, 7, 2]);
});

test("every name semiPilot gives an agent has a desk", () => {
  const py = fs.readFileSync(path.join(__dirname, "../../src/semipilot/activity.py"), "utf8");
  const names = [...py.slice(py.indexOf("DOING = {"), py.indexOf("_lock")).matchAll(/": \("([^"]+)", "([^"]+)"\)/g)];
  assert.ok(names.length >= 12);
  for (const [, what, name] of names) assert.ok(parseDoing(`${what} · ${name} · opus`, []).role, name);
});

test("before the build it names the changes; checks and waiting have words too", () => {
  const ch = [{ title: "A", status: "drafted", tasks: [] }, { title: "B", status: "drafted", tasks: [] }];
  assert.equal(parseDoing("reviewing the specs · critic · opus", ch).bubble, "Reviewing the specs: A, B");
  assert.equal(parseDoing("running your check: tests", ch).role, "checks");
  assert.equal(parseDoing("the agent service is busy, trying again in 5m", ch).role, null);
  assert.equal(parseDoing("", ch), null);
});

test("it needs you", () => {
  const s = read(project({ [STATE]: { pid: 7, asked: { kind: "approve", title: "Log" }, done: null }, [STAGE]: stage({ status: "proposed" }) }), true);
  assert.deepStrictEqual([s.mode, s.note], ["asking", "Your approval is needed: Log"]);
});

test("a process that is gone is a pause, not work", () => {
  const s = read(project({ [STATE]: { pid: 7, doing: "planning · planner · opus", done: null }, [STAGE]: stage() }), false);
  assert.deepStrictEqual([s.mode, s.active], ["paused", null]);
});

test("the request waits for a review until it is merged; only https links", () => {
  const open = { ...stage({ status: "open", mr: { url: "https://github.com/a/b/pull/1" } }) };
  const files = { [STATE]: { done: { code: 0, why: "" } }, [STAGE]: open, ".semipilot/stages/log/stage.json": open };
  const on = (b) => read(project({ ...files, ".git/HEAD": `ref: refs/heads/${b}\n` }), false);
  assert.deepStrictEqual([on("stage/log").mode, on("stage/log").url], ["review", open.mr.url]);
  assert.equal(on("main").mode, "idle");
  assert.equal(read(project({ [STAGE]: stage({ status: "open", mr: { url: "javascript:alert(1)" } }) }), false).url, "");
});

test("nothing there, half a file, or an odd change name breaks nothing", () => {
  assert.equal(read(project({}), false).mode, "idle");
  assert.equal(read(project({ [STATE]: "{\"pid\": 1" }), false).mode, "idle");
  const s = read(project({ [STATE]: { pid: 7, doing: "", done: null }, [STAGE]: stage({ changes: [{ id: "../../x", status: "building" }] }) }), true);
  assert.deepStrictEqual(s.changes[0].tasks, []);
});

test("a number that belongs to another process is not semiPilot", async () => {
  assert.equal(await isWorker(0), false);
  assert.equal(await isWorker(process.pid), false);
  assert.equal(workerPid(project({ [STATE]: { pid: 7, done: { code: 0 } } })), 0);
});

test("the demo shows every desk", () => {
  const roles = new Set(demo.SCENES.map(([, s]) => s.active && s.active.role).filter(Boolean));
  assert.equal(roles.size, 9);
  assert.equal(demo.at(0).active.role, "scoper");
});

test("the second copy semiPilot made is found from both sides, other worktrees are not", () => {
  const top = fs.realpathSync(project({ "app/.git/HEAD": "ref: refs/heads/main", "app/web/a": "" }));
  const app = path.join(top, "app");
  for (const [name, mark] of [["app-2", { n: 2 }], ["own", null]]) {
    const own = path.join(app, ".git/worktrees", name), dir = path.join(top, name);
    fs.mkdirSync(own, { recursive: true });
    fs.mkdirSync(path.join(dir, "web/.semipilot/runs"), { recursive: true });
    fs.writeFileSync(path.join(own, "gitdir"), path.join(dir, ".git") + "\n");
    fs.writeFileSync(path.join(own, "commondir"), "../..\n");
    fs.writeFileSync(path.join(dir, ".git"), `gitdir: ${own}\n`);
    if (mark) fs.writeFileSync(path.join(dir, "web/.semipilot/runs/copy.json"), JSON.stringify(mark));
  }
  assert.deepStrictEqual(copies(path.join(app, "web")), [{ n: 2, dir: path.join(top, "app-2/web") }]);
  assert.deepStrictEqual(copies(path.join(top, "app-2/web")), [{ n: 1, dir: path.join(app, "web") }]);
  assert.deepStrictEqual(copies(os.tmpdir()), []);
});
