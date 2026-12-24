// What semiPilot is doing, read from the files it writes anyway. Reads only: no commands, no model calls, no writes.
//
//   .semipilot/runs/chat/state.json                              the step that runs now, or what it asks (src/semipilot/chat.py)
//   .semipilot/runs/stage-<id>.json                              the stage: its changes and their status (stage.py)
//   openspec/changes/<change>/semipilot/implementation-progress.json   the tasks of the change being built (orchestrator.py)
"use strict";
const fs = require("fs");
const path = require("path");
const { execFile } = require("child_process");

// What semiPilot calls an agent (activity.py, DOING) -> who sits at the desk.
const DESK = {
  scoper: "scoper", drafter: "drafter", critic: "critic", planner: "planner",
  "plan critic": "plancritic", "fidelity critic": "plancritic",
  "test writer": "tester", "test fixer": "tester",
  implementer: "builder", builder: "builder", chore: "builder", reviewer: "reviewer",
};
const OPEN = ["drafting", "proposed", "approved", "building", "paused", "built", "open"];
const SAFE_ID = /^[a-z0-9][a-z0-9-]*$/i;

function readJson(file) {
  try {
    const d = JSON.parse(fs.readFileSync(file, "utf8"));
    return d && typeof d === "object" && !Array.isArray(d) ? d : null;
  } catch {
    return null; // not there, or being written at this very moment
  }
}

function currentBranch(root) {
  for (let dir = root; ; dir = path.dirname(dir)) { // the project may be a folder inside the repository
    const git = path.join(dir, ".git");
    try {
      const file = fs.statSync(git).isDirectory() ? git : path.resolve(dir, fs.readFileSync(git, "utf8").replace(/^gitdir:\s*/, "").trim());
      const m = /^ref: refs\/heads\/(.+)$/.exec(fs.readFileSync(path.join(file, "HEAD"), "utf8").trim());
      return m ? m[1] : "";
    } catch { /* not here: one up */ }
    if (path.dirname(dir) === dir) return "";
  }
}

/** The live file is not touched by a merge. A stage's folder comes to another branch only by merging it (stage.py, is_merged). */
function isMerged(root, s) {
  return s.status === "open" && SAFE_ID.test(String(s.id)) && currentBranch(root) !== s.branch
    && fs.existsSync(path.join(root, ".semipilot", "stages", s.id, "stage.json"));
}

/** The stage of the newest live file, unless that one is over. An older file says nothing about now. */
function newestStage(root) {
  const dir = path.join(root, ".semipilot", "runs");
  let names = [];
  try { names = fs.readdirSync(dir).filter((f) => /^stage-.*\.json$/.test(f)); } catch { return null; }
  const all = names.map((f) => {
    try { return { file: path.join(dir, f), at: fs.statSync(path.join(dir, f)).mtimeMs }; } catch { return null; }
  }).filter(Boolean).sort((a, b) => b.at - a.at);
  const s = all.length ? readJson(all[0].file) : null;
  return s && OPEN.includes(s.status) && !isMerged(root, s) ? s : null;
}

function tasksOf(root, id) {
  if (!SAFE_ID.test(String(id))) return [];
  const p = readJson(path.join(root, "openspec", "changes", id, "semipilot", "implementation-progress.json"));
  return ((p && Array.isArray(p.tasks) && p.tasks) || [])
    .map((t) => ({ id: String(t.id || ""), title: String(t.title || t.id || ""), status: String(t.status || "") }));
}

const upper = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);
const cut = (s, n) => (s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s);

/** `writing the code · implementer · sonnet · T2, attempt 1` -> who, and what the bubble says. */
function parseDoing(doing, changes) {
  const text = String(doing || "").trim();
  if (!text) return null;
  const parts = text.split(" · ");
  const check = /^running your check: (.*)$/.exec(parts[0]);
  if (check) return { role: "checks", bubble: `Running your check: ${check[1]}`, model: "", attempt: 0 };
  const role = DESK[parts[1]];
  if (!role) return { role: null, bubble: upper(text), model: "", attempt: 0 };
  const at = /^(T\d+)(?:, attempt (\d+))?$/.exec(parts[parts.length - 1]);
  const model = parts.length > 2 && !/^T\d+(,|$)/.test(parts[2]) ? parts[2] : "";
  const now = changes.find((c) => c.status === "building");
  let on = "";
  if (at && now) {
    const task = now.tasks.find((t) => t.id === at[1]);
    on = task ? task.title : "";
  }
  if (!on) on = now ? now.title : changes.filter((c) => c.status !== "done").map((c) => c.title).join(", ");
  return { role, bubble: cut(upper(parts[0]) + (on ? `: ${on}` : ""), 110), model, attempt: at && at[2] ? Number(at[2]) : 0 };
}

const NOTES = {
  proposed: "A proposal waits for you. Type /semipilot in the chat.",
  review: "Built. The request is waiting for your review.",
  paused: "Paused. Type /semipilot in the chat to go on.",
  stopped: "It stopped. Type /semipilot in the chat to see why.",
  idle: "Nothing is being built.",
};

function asking(a) {
  if (a.kind === "approve") return `Your approval is needed: ${a.title || "the proposal"}`;
  if (a.kind === "question") return String(a.question || a.prompt || "A question for you");
  if (a.kind === "ready") return `Not yet: ${a.name || "something your checks need is not running"}`;
  return String(a.prompt || "It needs an answer from you");
}

/** Everything the office shows, from one project folder. `alive` says whether the process that does the work still runs. */
function read(root, alive) {
  const st = readJson(path.join(root, ".semipilot", "runs", "chat", "state.json"));
  const s = newestStage(root);
  const round = s ? Number(s.round || 1) : 1;
  const changes = ((s && Array.isArray(s.changes) && s.changes) || []).filter((c) => Number(c.round || 1) === round)
    .map((c) => ({ title: String(c.title || c.id), status: String(c.status || ""), reason: String(c.reason || ""),
                   tasks: c.status === "building" ? tasksOf(root, c.id) : [] }));
  const url = String((s && s.mr && s.mr.url) || "");
  const out = { mode: "idle", title: s ? String(s.title || "") : "", active: null, since: 0, note: "", changes,
                cost: Number((s && s.cost) || 0), url: /^https:\/\//.test(url) ? url : "", pid: 0 };
  if (st && !st.done && alive) {
    out.pid = Number(st.pid) || 0;
    if (st.asked) return { ...out, mode: "asking", note: cut(asking(st.asked), 220) };
    out.mode = "working";
    out.since = Number(st.since) * 1000 || 0;
    out.active = parseDoing(st.doing, changes);
    if (!out.active) out.note = "Between two steps…";
    else if (!out.active.role) out.note = out.active.bubble;
    return out;
  }
  const why = (st && st.done && st.done.why) || (s && s.status === "paused" && s.paused) || "";
  if (s) out.mode = s.status === "open" ? "review" : s.status === "proposed" ? "proposed" : "paused";
  else if (why && Number(st.done.code) !== 0) out.mode = "stopped";
  out.note = NOTES[out.mode] + (why && out.mode !== "review" ? ` (${cut(String(why).split("\n")[0], 160)})` : "");
  return out;
}

/** Is that number still semiPilot's process? After a restart it may belong to something else. */
function isWorker(pid) {
  return new Promise((resolve) => {
    if (!Number.isInteger(pid) || pid <= 0) return resolve(false);
    try { process.kill(pid, 0); } catch (e) { if (e.code !== "EPERM") return resolve(false); }
    execFile("ps", ["-o", "stat=,command=", "-p", String(pid)], { timeout: 5000 }, (err, out) => {
      if (err && err.code === "ENOENT") return resolve(true); // no `ps` here: it is alive, that has to do
      out = String(out || "").trim();
      resolve(!out.startsWith("Z") && out.includes("semipilot"));
    });
  });
}

function workerPid(root) {
  const st = readJson(path.join(root, ".semipilot", "runs", "chat", "state.json"));
  return st && !st.done ? Number(st.pid) : 0;
}

/** The project's other copies that semiPilot made (src/semipilot/copies.py): [{ n, dir }], without this one. */
function copies(root) {
  for (let top = root; ; top = path.dirname(top)) {
    const git = path.join(top, ".git");
    try {
      let common = git;
      if (!fs.statSync(git).isDirectory()) {
        const own = path.resolve(top, fs.readFileSync(git, "utf8").replace(/^gitdir:\s*/, "").trim());
        common = path.resolve(own, fs.readFileSync(path.join(own, "commondir"), "utf8").trim());
      }
      const inside = path.relative(top, root), out = [{ n: 1, dir: path.join(path.dirname(common), inside) }];
      let names = [];
      try { names = fs.readdirSync(path.join(common, "worktrees")); } catch { /* only the project itself */ }
      for (const name of names) {
        try {
          const dir = path.join(path.dirname(fs.readFileSync(path.join(common, "worktrees", name, "gitdir"), "utf8").trim()), inside);
          const mark = readJson(path.join(dir, ".semipilot", "runs", "copy.json"));
          if (mark && Number(mark.n) > 1) out.push({ n: Number(mark.n), dir });
        } catch { /* a worktree that is gone */ }
      }
      const real = (d) => { try { return fs.realpathSync(d); } catch { return d; } };
      return out.filter((c) => real(c.dir) !== real(root)).sort((a, b) => a.n - b.n);
    } catch { /* not here: one up */ }
    if (path.dirname(top) === top) return [];
  }
}

module.exports = { copies, read, parseDoing, isWorker, workerPid };
