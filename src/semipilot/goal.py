"""Goals: one big outcome, split into OpenSpec changes that run side by side (0.6).

A goal is a folder `.semipilot/goals/<id>/` with
    goal.md        what the person wants, in their words (written by the /semipilot skill, edited by them)
    goal.yaml      the changes that deliver it, how they depend on each other and which paths each one may touch
    approval.json  the person's approval, pinned to a hash of goal.md, goal.yaml and every change it names

    goal: grow-onboarding
    title: New users pick a program and get told what to do today
    parallel: 2                     # changes running at once (1–4; default goals.parallel)
    budget:                         # for the whole goal, shared by its changes (each optional)
      max_premium_requests: 300
      max_cost_usd: 40
      wall_clock_hours: 10
    changes:
      - id: add-exercise-catalogue
        touches: ["src/lib/catalogue/**", "supabase/migrations/**"]
      - id: add-program-picker
        depends_on: [add-exercise-catalogue]
        touches: ["src/app/onboarding/**", "src/components/program-picker/**"]

What the scheduler (`semipilot goal run <id>`, or just `semipilot go`) guarantees:
- **Every change keeps every guarantee of a single run.** Each one is an ordinary `semipilot run` of an approved
  change, in its own git worktree, as its own process.
- **Inside a change, nothing runs in parallel.** Only whole changes do, up to `parallel` at once.
- **Changes that may touch the same files never run at the same time**, dependency or not; and a change's plan may
  not reach outside its `touches` (the plan is rejected and the planner told why), so the declared split holds.
- **A dependent change starts from its dependency's finished branch** (a stacked branch; its request targets the
  dependency's branch) — never from unfinished work.
- **One budget for the goal.** Usage of every change counts; each new change gets a share of what is left; nothing
  new starts once it is spent or the wall clock is up.
- **Quota, login and outage problems pause the goal**, not just one change: nothing new starts until you run it again.
- **The person approves twice, both up front:** every change at Gate 1, and the split itself (`semipilot goal
  approve`). A run's own gates (plan approval at medium risk, per-task review at high) still stop that change; the
  others go on, and `semipilot go` asks you about the waiting ones.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from ._yaml import yaml
from . import openspec as openspec_mod
from . import risk as risk_mod
from . import usage as usage_mod

GOALS_DIR = ".semipilot/goals"
GOAL_FILE = "goal.yaml"
INTENT_FILE = "goal.md"
APPROVAL_FILE = "approval.json"
MAX_PARALLEL = 4

# A run's stop reason → what the goal makes of it.
DONE = "completed"
WAITING = "waiting"      # a risk tier's gate: a person has to look (plan approval, task review)
NEEDS_YOU = "needs_you"  # stopped on something only a person can sort out (blocked, rejected plan, budget, …)
PAUSED = "paused"        # infrastructure: quota, login, outage — the goal stops starting new work
FAILED = "failed"        # the process ended without a usable checkpoint (see its log)
RUNNING = "running"
PENDING = "pending"
STATE_OF = {
    "completed": DONE,
    "plan_approval": WAITING, "task_review": WAITING,
    "quota_exhausted": PAUSED, "auth_failure": PAUSED, "agent_unavailable": PAUSED, "copilot_unavailable": PAUSED,
    "agent_start_failed": PAUSED,
}
HALTS_GOAL = ("quota_exhausted", "auth_failure", "agent_unavailable", "copilot_unavailable")


class GoalError(Exception):
    pass


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


# =============================================================================== the goal folder
@dataclass
class Goal:
    repo: Path
    id: str
    dir: Path
    data: dict = field(default_factory=dict)

    @property
    def title(self) -> str:
        return str(self.data.get("title") or self.id)

    @property
    def changes(self) -> list[dict]:
        out = []
        for c in self.data.get("changes") or []:
            if isinstance(c, str):
                c = {"id": c}
            out.append({"id": str(c.get("id") or ""), "depends_on": [str(d) for d in (c.get("depends_on") or [])],
                        "touches": [str(t) for t in (c.get("touches") or [])]})
        return out

    def change(self, cid: str) -> Optional[dict]:
        return next((c for c in self.changes if c["id"] == cid), None)

    def parallel(self, cfg: dict) -> int:
        raw = self.data.get("parallel") or (cfg.get("goals") or {}).get("parallel") or 2
        cap = int((cfg.get("goals") or {}).get("max_parallel") or 3)
        return max(1, min(int(raw), cap, MAX_PARALLEL))

    def budget(self, cfg: dict) -> dict:
        b = dict((cfg.get("goals") or {}).get("budget") or {})
        b.update({k: v for k, v in (self.data.get("budget") or {}).items() if v is not None})
        return b

    def rel(self, p: Optional[Path] = None) -> str:
        return str((p or self.dir).relative_to(self.repo))

    # ---- approval
    def content_hash(self) -> str:
        h = hashlib.sha256()
        for name in (INTENT_FILE, GOAL_FILE):
            p = self.dir / name
            h.update(name.encode())
            h.update(p.read_bytes() if p.exists() else b"")
        for c in self.changes:
            ch = openspec_mod.find(self.repo, c["id"], archived_ok=True)
            h.update(c["id"].encode())
            h.update((ch.content_hash() if ch else "missing").encode())
        return h.hexdigest()[:16]

    def approval(self) -> Optional[dict]:
        p = self.dir / APPROVAL_FILE
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            return {"invalid": True}

    def approval_problems(self) -> list[str]:
        a = self.approval()
        if a is None:
            return [f"the goal is not approved yet: `semipilot goal approve {self.id}`"]
        if a.get("invalid") or a.get("hash") != self.content_hash():
            return [f"the goal or one of its changes was edited after the approval: check it again, then "
                    f"`semipilot goal approve {self.id}`"]
        return []


def goals_root(repo: Path) -> Path:
    return Path(repo) / GOALS_DIR


def list_goals(repo: Path) -> list[str]:
    root = goals_root(repo)
    if not root.is_dir():
        return []
    return sorted(d.name for d in root.iterdir() if (d / GOAL_FILE).exists())


def is_goal(repo: Path, gid: Optional[str]) -> bool:
    return bool(gid) and (goals_root(repo) / str(gid) / GOAL_FILE).exists()


def load(repo: Path, gid: str) -> Goal:
    d = goals_root(repo) / gid
    p = d / GOAL_FILE
    if not p.exists():
        raise GoalError(f"no goal '{gid}' ({GOALS_DIR}/{gid}/{GOAL_FILE} is missing)")
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except Exception as e:  # noqa: BLE001
        raise GoalError(f"{GOALS_DIR}/{gid}/{GOAL_FILE} is not valid YAML: {e}") from e
    if not isinstance(data, dict):
        raise GoalError(f"{GOALS_DIR}/{gid}/{GOAL_FILE} must be a mapping with `changes:`")
    return Goal(Path(repo), gid, d, data)


# =============================================================================== validation and the split
def _plain(pattern: str) -> bool:
    return not any(ch in pattern for ch in "*?[")


def glob_prefix(pattern: str) -> str:
    """The literal part of a glob, up to its first wildcard (`src/app/**/x.ts` → `src/app/`)."""
    p = pattern.replace("\\", "/")
    p = p[2:] if p.startswith("./") else p
    cut = min([i for i in (p.find(ch) for ch in "*?[") if i != -1] or [len(p)])
    return p[:cut]


def globs_overlap(a: list[str], b: list[str]) -> bool:
    """Could one file be matched by a pattern of `a` and one of `b`? Two plain files overlap only when they are the
    same file; a file and a glob when the glob matches it; anything else when one literal prefix contains the other
    — on the safe side: `src/**` and `src/app/**` overlap, `src/app/**` and `src/lib/**` do not."""
    for x in a:
        for y in b:
            px, py = glob_prefix(x), glob_prefix(y)
            if _plain(x) and _plain(y) and not x.endswith("/") and not y.endswith("/"):
                hit = px == py
            elif _plain(x) and not x.endswith("/"):
                hit = risk_mod.path_matches(px, y)
            elif _plain(y) and not y.endswith("/"):
                hit = risk_mod.path_matches(py, x)
            else:
                hit = px.startswith(py) or py.startswith(px)
            if hit:
                return True
    return False


def topo(changes: list[dict]) -> list[dict]:
    by_id = {c["id"]: c for c in changes}
    out, seen, stack = [], set(), set()

    def visit(c: dict) -> None:
        if c["id"] in seen:
            return
        if c["id"] in stack:
            raise GoalError(f"the changes depend on each other in a circle (at {c['id']})")
        stack.add(c["id"])
        for d in c["depends_on"]:
            if d in by_id:
                visit(by_id[d])
        stack.discard(c["id"])
        seen.add(c["id"])
        out.append(c)

    for c in changes:
        visit(c)
    return out


def ancestors(goal: Goal, cid: str) -> set:
    by_id = {c["id"]: c for c in goal.changes}
    out, todo = set(), list((by_id.get(cid) or {}).get("depends_on") or [])
    while todo:
        d = todo.pop()
        if d not in out:
            out.add(d)
            todo += (by_id.get(d) or {}).get("depends_on") or []
    return out


def check(goal: Goal, need_approved_changes: bool = True) -> tuple[list[str], list[str]]:
    """(errors, notes) for a goal: the file, its changes, their dependencies and their declared paths."""
    errors, notes = [], []
    changes = goal.changes
    if str(goal.data.get("goal") or goal.id) != goal.id:
        errors.append(f"`goal: {goal.data.get('goal')}` does not match the folder name {goal.id}")
    if not changes:
        errors.append("no changes: list the OpenSpec changes that deliver the goal under `changes:`")
    ids = [c["id"] for c in changes]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        errors.append(f"change {dup} is listed twice")
    for c in changes:
        cid = c["id"]
        if not cid:
            errors.append("a change without an `id`")
            continue
        ch = openspec_mod.find(goal.repo, cid, archived_ok=False)
        if ch is None:
            errors.append(f"{cid}: no active change openspec/changes/{cid}/ — propose it first")
        elif not ch.uses_semipilot():
            errors.append(f"{cid}: uses the {ch.schema() or 'spec-driven'} schema, not semipilot — only semipilot "
                          "changes can run unattended")
        elif ch.interactive():
            errors.append(f"{cid}: says `Delivery: interactive` — a goal runs its changes in the loop")
        elif need_approved_changes:
            if ch.approval() is None:
                errors.append(f"{cid}: not approved at Gate 1 yet (`/semipilot {cid}` in the chat, then `approve`)")
            elif ch.approval_problems():
                errors.append(f"{cid}: edited after its approval — run the critic again and approve it")
        if not c["touches"]:
            errors.append(f"{cid}: `touches:` is empty — name the folders or globs this change may change, so changes "
                          "that share files never run at the same time")
        for d in c["depends_on"]:
            if d not in ids:
                errors.append(f"{cid}: depends on {d}, which is not a change of this goal")
            if d == cid:
                errors.append(f"{cid}: depends on itself")
    try:
        topo(changes)
    except GoalError as e:
        errors.append(str(e))
    if not errors:
        serial = []
        for i, a in enumerate(changes):
            for b in changes[i + 1:]:
                related = a["id"] in ancestors(goal, b["id"]) or b["id"] in ancestors(goal, a["id"])
                if not related and globs_overlap(a["touches"], b["touches"]):
                    serial.append(f"{a['id']} ↔ {b['id']}")
        if serial:
            notes.append("these may touch the same files, so they will not run at the same time: " + ", ".join(serial))
        p = goal.parallel({})
        roots = [c for c in changes if not c["depends_on"]]
        notes.append(f"{len(changes)} change(s), {len(roots)} can start right away, up to {p} at once")
    return errors, notes


def approve(goal: Goal) -> dict:
    errors, _ = check(goal)
    if errors:
        raise GoalError("cannot approve the goal:\n  - " + "\n  - ".join(errors))
    rec = {"goal": goal.id, "hash": goal.content_hash(), "at": now(), "by": os.environ.get("USER") or "you",
           "changes": [c["id"] for c in goal.changes]}
    (goal.dir / APPROVAL_FILE).write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
    return rec


# =============================================================================== state (untracked)
def state_path(cfg: dict, repo: Path, gid: str) -> Path:
    base = Path(os.path.expandvars(os.path.expanduser(cfg.get("state_dir", "~/.semipilot/state"))))
    d = base / Path(repo).name / f"goal-{gid}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def worktree_root(cfg: dict, repo: Path, gid: str) -> Path:
    raw = (cfg.get("goals") or {}).get("worktree_dir") or "~/.semipilot/worktrees"
    return Path(os.path.expandvars(os.path.expanduser(str(raw)))) / Path(repo).name / gid


class State:
    def __init__(self, path: Path):
        self.path = path
        self.data: dict = {"changes": {}}
        if path.exists():
            try:
                self.data = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                pass
        self.data.setdefault("changes", {})

    def of(self, cid: str) -> dict:
        return self.data["changes"].setdefault(cid, {"status": PENDING})

    def save(self) -> None:
        self.path.write_text(json.dumps(self.data, indent=2), encoding="utf-8")


def load_state(cfg: dict, repo: Path, gid: str) -> State:
    return State(state_path(cfg, repo, gid) / "state.json")


def worktree_of(cfg: dict, repo: Path, cid: str) -> Optional[Path]:
    """The worktree a goal built change `cid` in, if any (so `semipilot approve/resume/review <cid>` act there)."""
    for gid in list_goals(repo):
        st = load_state(cfg, repo, gid)
        wt = (st.data["changes"].get(cid) or {}).get("worktree")
        if wt and Path(wt).is_dir():
            return Path(wt)
    return None


def pid_alive(pid: Optional[int]) -> bool:
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except (OSError, ValueError):
        return False
    return True


def child_progress(wt: Optional[str], cid: str) -> Optional[dict]:
    """The run checkpoint of `cid` in its worktree (None when no run started there)."""
    if not wt:
        return None
    from .config import Layout
    p = Layout(Path(wt)).progress(cid)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return None


def spent(state: State, premium_price: Optional[float]) -> dict:
    """What the goal's changes used so far: calls, premium requests, dollars (as far as the CLIs report)."""
    total = {"premium_requests": 0.0, "cost_usd": 0.0, "known_cost": False}
    for cid, s in state.data["changes"].items():
        p = child_progress(s.get("worktree"), cid)
        if not p:
            continue
        b = p.get("budget") or {}
        t = ((b.get("usage") or {}).get("total")) or {}
        total["premium_requests"] += float(t.get("premium_requests") or 0)
        usd = usage_mod.estimated_cost({"total": t}, premium_price)
        if usd is None and b.get("cost_usd"):
            usd = float(b["cost_usd"])
        if usd is not None:
            total["cost_usd"] += usd
            total["known_cost"] = True
    return total


# =============================================================================== git helpers
def git(repo: Path, *args: str, check: bool = True) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise GoalError(f"git {' '.join(args)} failed: {(r.stderr or r.stdout).strip()[-400:]}")
    return r.stdout.strip()


def branch_exists(repo: Path, name: str) -> bool:
    return subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{name}"], cwd=repo,
                          capture_output=True).returncode == 0


def setup_commands(cfg: dict, wt: Path) -> list[str]:
    """What makes a fresh worktree ready for the checks: `goals.setup`, or (auto) the lockfile's install command."""
    raw = (cfg.get("goals") or {}).get("setup", "auto")
    if isinstance(raw, list):
        return [str(c) for c in raw]
    if str(raw).lower() in ("", "none", "false"):
        return []
    for lock, cmd in (("pnpm-lock.yaml", "pnpm install --frozen-lockfile"), ("yarn.lock", "yarn install --frozen-lockfile"),
                      ("bun.lockb", "bun install --frozen-lockfile"), ("package-lock.json", "npm ci")):
        if (wt / lock).exists():
            return [cmd]
    return []


def prepare_worktree(repo: Path, cfg: dict, goal: Goal, cid: str, start: str, merge: list[str], log) -> Path:
    """A worktree for `cid` on a fresh launch branch at `start` (other dependencies merged in), with the untracked
    files the checks need copied over and the project's install command run."""
    root = worktree_root(cfg, repo, goal.id)
    wt = root / cid
    launch = f"semipilot-goal/{goal.id}/{cid}"
    if wt.exists():
        git(repo, "worktree", "remove", "--force", str(wt), check=False)
        shutil.rmtree(wt, ignore_errors=True)
    git(repo, "worktree", "prune", check=False)
    if branch_exists(repo, launch):
        git(repo, "branch", "-D", launch, check=False)
    root.mkdir(parents=True, exist_ok=True)
    git(repo, "worktree", "add", "-b", launch, str(wt), start)
    for other in merge:
        r = subprocess.run(["git", "merge", "--no-edit", other], cwd=wt, capture_output=True, text=True)
        if r.returncode != 0:
            subprocess.run(["git", "merge", "--abort"], cwd=wt, capture_output=True)
            raise GoalError(f"its dependencies {start} and {other} conflict — merge them by hand first")
    for rel in ((cfg.get("goals") or {}).get("copy") or []):
        src = repo / rel
        if src.is_file() and not (wt / rel).exists():
            (wt / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, wt / rel)
    user_cfg = repo / ".semipilot" / "config.yaml"
    if user_cfg.exists() and not (wt / ".semipilot" / "config.yaml").exists():  # private mode: config not committed
        (wt / ".semipilot").mkdir(exist_ok=True)
        shutil.copy2(user_cfg, wt / ".semipilot" / "config.yaml")
    for cmd in setup_commands(cfg, wt):
        log(f"{cid}: setting up the worktree: {cmd}")
        r = subprocess.run(cmd, shell=True, cwd=wt, capture_output=True, text=True)
        if r.returncode != 0:
            raise GoalError(f"`{cmd}` failed in the worktree:\n{(r.stdout + r.stderr)[-800:]}")
    return wt


# =============================================================================== the scheduler
Spawn = Callable[[list, Path, dict, Path], "subprocess.Popen"]


def default_spawn(argv: list, cwd: Path, env: dict, log_path: Path):
    log = open(log_path, "a", encoding="utf-8")
    kw = {"start_new_session": True} if os.name != "nt" else {}
    return subprocess.Popen(argv, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **kw)


class Scheduler:
    """Runs a goal's changes: preflight (questions) in your checkout, then up to `parallel` runs at once, each in its
    own worktree and process. Re-entrant: run it again after any stop and it picks up where things are."""

    def __init__(self, repo: Path, cfg: dict, goal: Goal, say: Callable[[str], None] = print,
                 spawn: Spawn = default_spawn, sleep_fn=time.sleep, poll_seconds: float = 15.0,
                 ask: Optional[Callable[[str], str]] = None):
        self.repo = Path(repo).resolve()
        self.cfg = cfg
        self.goal = goal
        self.say = say
        self.spawn = spawn
        self.sleep = sleep_fn
        self.poll = poll_seconds
        self.ask = ask                      # interactive questions (None = never ask; waiting changes stay waiting)
        self.state = load_state(cfg, self.repo, goal.id)
        self.sdir = state_path(cfg, self.repo, goal.id)
        self.procs: dict = {}               # cid → Popen
        self.halted: Optional[str] = None   # a quota/login/outage stop: start nothing new

    def log(self, msg: str) -> None:
        self.say(f"[{dt.datetime.now().strftime('%H:%M:%S')}] {msg}")

    # ---- status of one change
    def refresh(self, cid: str) -> str:
        s = self.state.of(cid)
        proc = self.procs.get(cid)
        if proc is not None:
            code = proc.poll()
            if code is None:
                s["status"] = RUNNING
                return RUNNING
            del self.procs[cid]
            s["pid"] = None
            s["ended_at"] = now()
        elif s.get("status") == RUNNING and pid_alive(s.get("pid")):
            return RUNNING  # started by an earlier `goal run` that is still going
        p = child_progress(s.get("worktree"), cid)
        if s.get("status") in (PENDING,) and not p:
            return PENDING
        if p is None:
            if s.get("status") == RUNNING:
                s["status"] = FAILED
                s["detail"] = f"the run ended before it started work — see {s.get('log')}"
            return s.get("status") or PENDING
        reason = p.get("stop_reason")
        if reason is None:
            if s.get("status") == RUNNING:  # the process is gone mid-run (killed, machine slept): resumable
                s["status"], s["reason"], s["detail"] = PAUSED, "interrupted", "the run process ended mid-run"
            return s.get("status")
        s["reason"] = reason
        s["detail"] = p.get("stop_detail") or ""
        s["branch"] = p.get("branch")
        s["status"] = STATE_OF.get(reason, NEEDS_YOU)
        if reason in HALTS_GOAL:
            self.halted = reason
        return s["status"]

    # ---- the budget
    def premium_price(self) -> Optional[float]:
        price = (self.cfg.get("cost") or {}).get("premium_request_usd")
        return float(price) if price else None

    def budget_left(self) -> tuple[Optional[str], dict]:
        """(why nothing new may start, or None; the caps for the next change)."""
        b = self.goal.budget(self.cfg)
        used = spent(self.state, self.premium_price())
        started = self.state.data.get("started_at")
        hours = b.get("wall_clock_hours")
        if hours and started:
            elapsed = (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(started)).total_seconds() / 3600
            if elapsed >= float(hours):
                return f"the goal's wall clock ({hours} h) is up", {}
        caps: dict = {}
        open_changes = [c for c in self.goal.changes if self.state.of(c["id"]).get("status") != DONE]
        share = max(1, min(self.goal.parallel(self.cfg), len(open_changes)))
        if b.get("max_premium_requests"):
            left = float(b["max_premium_requests"]) - used["premium_requests"]
            if left <= 0:
                return f"the goal's premium requests are used up ({used['premium_requests']:g} of {b['max_premium_requests']})", {}
            caps["max_premium_requests"] = round(left / share, 1)
        if b.get("max_cost_usd"):
            left = float(b["max_cost_usd"]) - used["cost_usd"]
            if left <= 0:
                return f"the goal's spend cap is reached (${used['cost_usd']:.2f} of ${float(b['max_cost_usd']):.2f})", {}
            caps["max_cost_usd"] = round(left / share, 2)
        return None, caps

    # ---- scheduling
    def running_touches(self) -> list[tuple[str, list[str]]]:
        return [(c["id"], c["touches"]) for c in self.goal.changes if self.state.of(c["id"]).get("status") == RUNNING]

    def ready(self) -> list[dict]:
        """Changes not started yet whose dependencies are done and whose files no running change may touch."""
        out = []
        for c in topo(self.goal.changes):
            s = self.state.of(c["id"])
            if s.get("status") != PENDING or s.get("worktree"):
                continue
            if any(self.state.of(d).get("status") != DONE for d in c["depends_on"]):
                continue
            clash = next((rid for rid, t in self.running_touches() if globs_overlap(t, c["touches"])), None)
            if clash:
                s["note"] = f"waits for {clash} (they may touch the same files)"
                continue
            out.append(c)
        return out

    def start_point(self, c: dict) -> tuple[str, str, list[str]]:
        """(start commit-ish, the request's target branch, branches to merge in) for change `c`."""
        base = self.state.data["base"]
        deps = [self.state.of(d).get("branch") for d in c["depends_on"]]
        deps = [d for d in deps if d]
        if not deps:
            return base, base, []
        if len(deps) == 1:
            return deps[0], deps[0], []
        return deps[0], base, deps[1:]

    def launch(self, c: dict, verb: str, caps: dict) -> bool:
        cid = c["id"]
        s = self.state.of(cid)
        log_path = self.sdir / f"{cid}.log"
        if verb == "run":
            start, target, merge = self.start_point(c)
            try:
                wt = prepare_worktree(self.repo, self.cfg, self.goal, cid, start, merge, self.log)
            except GoalError as e:
                s.update({"status": NEEDS_YOU, "reason": "worktree", "detail": str(e)})
                self.log(f"{cid}: cannot start — {e}")
                return False
            s.update({"worktree": str(wt), "target": target, "log": str(log_path)})
        wt = Path(s["worktree"])
        env = dict(os.environ)
        env["SEMIPILOT_GOAL"] = json.dumps({"id": self.goal.id, "scope": c["touches"], "base": s.get("target"),
                                            "budget": caps})
        argv = [sys.executable, "-m", "semipilot", "--repo", str(wt), verb, cid]
        proc = self.spawn(argv, wt, env, log_path)
        self.procs[cid] = proc
        s.update({"status": RUNNING, "pid": getattr(proc, "pid", None), "started_at": s.get("started_at") or now(),
                  "action": None, "note": None, "verb": verb})
        self.log(f"{cid}: {verb} started in {wt}" + (f" (from {s.get('target')})" if verb == "run" else ""))
        return True

    def preflight(self) -> list[str]:
        """The planner's questions for every change not started yet, in your checkout (so you answer them in one
        sitting). Returns the question files still waiting for answers."""
        from .orchestrator import Loop, NeedsAnswers, PreflightError
        from .runner import HaltRun
        from .config import Layout
        waiting = []
        for c in topo(self.goal.changes):
            s = self.state.of(c["id"])
            if s.get("worktree") or s.get("preflight") == "ok":
                continue
            loop = Loop(self.repo, self.cfg, c["id"])
            try:
                loop.run(preflight_only=True)
                s["preflight"] = "ok"
            except NeedsAnswers as q:
                waiting.append(Layout(self.repo).rel(q.path))
            except PreflightError as e:
                raise GoalError(f"{c['id']} cannot start: {e}") from e
            except HaltRun as h:
                raise GoalError(f"{c['id']}: the planner's questions stopped on {h.reason} — {h.detail.strip()[-300:]}"
                                " — fix it, then `semipilot go` again") from h
            self.state.save()
        return waiting

    def ask_about_waiting(self) -> None:
        """For changes stopped at a gate or for a person, ask what to do (only with a terminal to ask on)."""
        if not self.ask:
            return
        for c in self.goal.changes:
            cid = c["id"]
            s = self.state.of(cid)
            st, reason = s.get("status"), s.get("reason")
            if st == WAITING and reason == "plan_approval":
                ans = self.ask(f"{cid}: the plan waits for you ({s.get('detail', '')[:200]}). Approve it? [y/N] ")
                if ans.strip().lower().startswith("y"):
                    s["action"] = "approve"
            elif st == WAITING and reason == "task_review":
                ans = self.ask(f"{cid}: {s.get('detail', '')[:240]}\n  Accept that task and go on? [y/N] ")
                if ans.strip().lower().startswith("y"):
                    s["action"] = "resume"
            elif st in (NEEDS_YOU, FAILED) and s.get("worktree"):
                ans = self.ask(f"{cid}: stopped ({reason}: {s.get('detail', '')[:200]}). Resume it now? [y/N] ")
                if ans.strip().lower().startswith("y"):
                    s["action"] = "resume"
            elif st == PAUSED and s.get("worktree"):
                s["action"] = "resume"  # infrastructure stops resume by themselves once you run the goal again

    def stop_children(self) -> None:
        for cid, proc in list(self.procs.items()):
            try:
                if os.name != "nt":
                    os.killpg(proc.pid, signal.SIGINT)
                else:
                    proc.send_signal(signal.SIGINT)
            except (OSError, AttributeError):
                pass
        deadline = time.monotonic() + 90
        for cid, proc in list(self.procs.items()):
            try:
                proc.wait(timeout=max(1, deadline - time.monotonic()))
            except Exception:  # noqa: BLE001
                proc.kill()
            s = self.state.of(cid)
            s.update({"status": PAUSED, "reason": "interrupted", "detail": "stopped with Ctrl-C", "pid": None})
        self.procs.clear()
        self.state.save()

    def run(self) -> int:
        problems = self.goal.approval_problems()
        if problems:
            raise GoalError(problems[0])
        errors, _ = check(self.goal)
        if errors:
            raise GoalError("the goal does not hold any more:\n  - " + "\n  - ".join(errors))
        if "base" not in self.state.data:
            branch = git(self.repo, "rev-parse", "--abbrev-ref", "HEAD")
            if branch == "HEAD":
                raise GoalError("detached HEAD: check out the branch the goal should be built on")
            self.state.data["base"] = branch
        busy = [cid for cid, st in self.state.data["changes"].items()
                if st.get("status") == RUNNING and pid_alive(st.get("pid"))]
        if busy:
            raise GoalError(f"this goal is already running ({', '.join(busy)}): wait for it, or stop it with Ctrl-C "
                            "in the terminal that runs it")
        if git(self.repo, "status", "--porcelain", "--untracked-files=no"):
            raise GoalError("your working tree has uncommitted changes: commit or stash them first")
        waiting = self.preflight()
        if waiting:
            self.state.save()
            self.say("\nThe planners have questions before these changes can start — answer them in one go:")
            for w in waiting:
                self.say(f"  {w}")
            self.say("Fill in each `Answer:` line, save, then run `semipilot go` again.")
            return 3
        self.state.data.setdefault("started_at", now())
        for c in self.goal.changes:
            self.refresh(c["id"])
        self.ask_about_waiting()
        self.halted = None
        self.state.save()
        try:
            while True:
                for c in self.goal.changes:
                    self.refresh(c["id"])
                self.state.save()
                why, caps = self.budget_left()
                if self.halted:
                    why = why or f"a run stopped on {self.halted}: nothing new starts until you run the goal again"
                slots = self.goal.parallel(self.cfg) - len(self.procs)
                if not why and slots > 0:
                    # first the changes a person just cleared, then new ones
                    for c in self.goal.changes:
                        s = self.state.of(c["id"])
                        if slots > 0 and s.get("action") and c["id"] not in self.procs:
                            clash = next((rid for rid, t in self.running_touches()
                                          if rid != c["id"] and globs_overlap(t, c["touches"])), None)
                            if not clash and self.launch(c, s["action"], caps):
                                slots -= 1
                    for c in self.ready():  # one at a time: a launch changes what the next may overlap
                        if slots <= 0:
                            break
                        if any(globs_overlap(t, c["touches"]) for _, t in self.running_touches()):
                            continue
                        if self.launch(c, "run", caps):
                            slots -= 1
                self.state.save()
                if not self.procs:
                    break
                if why:
                    self.log(f"not starting anything new: {why} — waiting for the running change(s) to finish")
                self.sleep(self.poll)
        except KeyboardInterrupt:
            self.say("\nStopping the running changes (they finish their current step and can be resumed)…")
            self.stop_children()
            return 130
        self.state.save()
        self.say("")
        for line in summary_lines(self.repo, self.cfg, self.goal, self.state):
            self.say(line)
        states = [self.state.of(c["id"]).get("status") for c in self.goal.changes]
        if all(st == DONE for st in states):
            return 0
        return 3 if any(st in (WAITING, NEEDS_YOU, PENDING, PAUSED) for st in states) else 2


# =============================================================================== reporting
def summary_lines(repo: Path, cfg: dict, goal: Goal, state: State) -> list[str]:
    price = (cfg.get("cost") or {}).get("premium_request_usd")
    used = spent(state, float(price) if price else None)
    done = sum(1 for c in goal.changes if state.of(c["id"]).get("status") == DONE)
    lines = [f"Goal {goal.id}: {goal.title} — {done}/{len(goal.changes)} change(s) done"]
    cost = f"${used['cost_usd']:.2f}" if used["known_cost"] else "not reported"
    lines.append(f"  used so far: {used['premium_requests']:g} premium request(s), cost {cost}")
    for c in topo(goal.changes):
        s = state.of(c["id"])
        st = s.get("status") or PENDING
        p = child_progress(s.get("worktree"), c["id"]) or {}
        tasks = p.get("tasks") or []
        tdone = sum(1 for t in tasks if t.get("status") == "done")
        verdict = ((p.get("review") or {}).get("verdict") or "")
        mr = (p.get("mr") or {}).get("url")
        bits = [st]
        if tasks:
            bits.append(f"{tdone}/{len(tasks)} tasks")
        if (p.get("risk") or {}).get("effective"):
            bits.append(f"{p['risk']['effective']} risk")
        if verdict:
            bits.append(f"reviewer: {verdict.replace('_', ' ')}")
        if s.get("reason") and st != DONE:
            bits.append(s["reason"])
        lines.append(f"  {c['id']:<34} {', '.join(bits)}")
        if mr:
            lines.append(f"  {'':<34} request: {mr}")
        elif st == DONE and p.get("branch"):
            lines.append(f"  {'':<34} branch {p['branch']} → `semipilot go {c['id']}` opens the request")
        if st in (WAITING, NEEDS_YOU, FAILED) and s.get("detail"):
            lines.append(f"  {'':<34} {s['detail'].strip().splitlines()[-1][:160]}")
        if s.get("note") and st == PENDING:
            lines.append(f"  {'':<34} {s['note']}")
    states = [state.of(c["id"]).get("status") for c in goal.changes]
    if all(st == DONE for st in states):
        lines.append("Next: review each change (`semipilot review <id>`), merge them in the order above, then "
                     "`semipilot go <id>` on the base branch archives each one.")
    else:
        lines.append("Next: `semipilot go` — it asks about the changes that wait for you and starts the rest.")
    return lines


def clean(repo: Path, cfg: dict, goal: Goal, say=print) -> None:
    """Remove the goal's worktrees and launch branches (run branches and their commits stay)."""
    state = load_state(cfg, repo, goal.id)
    for cid, s in state.data["changes"].items():
        if s.get("status") == RUNNING and pid_alive(s.get("pid")):
            raise GoalError(f"{cid} is still running (pid {s.get('pid')})")
    for cid, s in state.data["changes"].items():
        wt = s.get("worktree")
        if wt:
            git(repo, "worktree", "remove", "--force", wt, check=False)
            shutil.rmtree(wt, ignore_errors=True)
            say(f"removed the worktree of {cid}")
        launch = f"semipilot-goal/{goal.id}/{cid}"
        if branch_exists(repo, launch):
            git(repo, "branch", "-D", launch, check=False)
        s["worktree"] = None
    git(repo, "worktree", "prune", check=False)
    state.save()
