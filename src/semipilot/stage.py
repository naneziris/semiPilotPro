"""Stages: the one way to use semiPilot.

    semipilot "what I want"     start something (or correct the stage whose request is open)
    semipilot                   continue: whatever is next

A stage is what a person approves once and then leaves alone: 1 to `stage.max_changes` OpenSpec changes, built one after
another on one branch, ending in one draft request.

    scope (agent, read-only) -> questions (person) -> draft (agent) -> critic per change (fresh agent) -> plan of the
    risky change -> present -> APPROVE (person) -> build each change -> archive -> one draft request -> MERGE (person)

What keeps it running for hours:
- everything a person has to answer is asked before the approval: the questions, and the plan of the one risky change a
  stage may have (it goes first, so its plan is made against code that exists);
- a change that gets stuck is undone (the branch goes back to where it started) and listed; the changes that do not need
  it are built. Nothing is built on top of half-done work;
- a usage limit is waited out (runner.wait_for_quota); a lost login or a long outage pauses the stage, and `semipilot`
  continues it.

How a change is built: `full` is the loop (orchestrator.py) with all its guarantees, on the stage's branch; `light` is one
agent call proven with `semipilot verify` (changes.verify).

State: `.semipilot/stages/<id>/stage.json`, committed on the stage's branch when it is proposed, approved and finished. Its
presence in the base branch proves that the stage was merged, whatever the kind of merge. While a stage is being built
the newest state is in `.semipilot/runs/stage-<id>.json` (untracked), so building never dirties the tree.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Optional

from . import activity
from . import changes as changes_mod
from . import forecast, forge, guard, ready, record
from . import openspec as osm
from . import review as review_mod
from . import risk as risk_mod
from . import copies, looks, screens, size, taskplan
from .activity import spent
from .config import Layout, instructions_file, knowledge_layer_present
from .harness import UnknownHarnessError, get_harness
from .orchestrator import (Git, Loop, PreflightError, Progress, _filled_text, blocked_question, render_prompt, run_checks,
                           telling)
from .runner import HaltRun, Runner

STAGES = "stages"
# Stops of a full build that have nothing to do with the change: the stage pauses and continues from there.
PAUSES = ("auth_failure", "quota_exhausted", "agent_unavailable", "copilot_unavailable", "agent_start_failed", "not_ready")
PACKAGE = re.compile(r"^(@[a-z0-9][\w.-]*/)?[A-Za-z0-9][\w.-]*(\[[\w,-]+\])?((@|==|>=|~=)[\w.^~*-]+)?$")
ISSUE = re.compile(r"#\d+|https?://\S+/(issues|work_items)/\d+\S*")
RISKY = ("medium", "high")
YES = ("y", "yes", "ok", "approve")


class StageError(Exception):
    """Something a person has to fix before the stage can go on; the message says what."""


class NeedsPerson(Exception):
    """There is a question and no terminal to ask it on."""


_counted = 0.0  # how much of `activity.spent()` is already in a stage's cost


def _run_git(repo: Path, *args: str, timeout: Optional[int] = None) -> tuple[int, str]:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return 124, ""
    return r.returncode, (r.stdout if r.returncode == 0 else r.stderr).strip()


def slug(text: str, words: int = 5) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", text.lower())[:words])[:40].strip("-") or "stage"


def first_line(text: str, limit: int = 200) -> str:
    lines = [l.strip() for l in str(text or "").splitlines() if l.strip()]
    return lines[0][:limit] if lines else ""


def installer(repo: Path) -> Optional[list[str]]:
    """The command that adds packages to this project, from its lockfile or manifest."""
    for f, cmd in (("pnpm-lock.yaml", ["pnpm", "add"]), ("yarn.lock", ["yarn", "add"]), ("bun.lockb", ["bun", "add"]),
                   ("bun.lock", ["bun", "add"]), ("package.json", ["npm", "install"]), ("uv.lock", ["uv", "add"]),
                   ("poetry.lock", ["poetry", "add"])):
        if (Path(repo) / f).exists():
            return cmd
    return None


# ------------------------------------------------------------------------------- telling the person
def notify(cfg: dict, title: str, message: str) -> None:
    """A desktop notification and the person's own command (`notify.command`). Never fails a stage."""
    n = cfg.get("notify") or {}
    if n.get("desktop", True):
        argv = None
        if sys.platform == "darwin":
            argv = ["osascript", "-e", "on run argv", "-e", "display notification (item 1 of argv) with title (item 2 of argv)",
                    "-e", "end run", message, title]
        elif shutil.which("notify-send"):
            argv = ["notify-send", title, message]
        if argv:
            try:
                subprocess.run(argv, capture_output=True, timeout=15)
            except Exception:  # noqa: BLE001
                pass
    if n.get("command"):
        try:
            subprocess.run(str(n["command"]), shell=True, capture_output=True, timeout=60,
                           env=dict(os.environ, SEMIPILOT_TITLE=title, SEMIPILOT_MESSAGE=message))
        except Exception:  # noqa: BLE001
            pass


def keep_awake(cfg: dict) -> Optional[subprocess.Popen]:
    """macOS: no idle sleep while this process lives (a closed lid still sleeps)."""
    if sys.platform != "darwin" or not (cfg.get("stage") or {}).get("keep_awake", True) or not shutil.which("caffeinate"):
        return None
    try:
        return subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return None


# ------------------------------------------------------------------------------- the stage's state
LOOK = re.compile(r"(?:the\s+)?look(?:\s+only)?\s*:\s*(\S.*)", re.IGNORECASE | re.DOTALL)
FIX = re.compile(r"fix\s+(all|\d+(?:[\s,]+(?:and\s+)?\d+)*)[.!]?$", re.IGNORECASE)


def finding_line(x: dict) -> str:
    """One finding of the reviewer in one line, with its place."""
    where = f" (`{x['file']}`" + (f" line {x['line']}" if x.get("line") else "") + ")" if x.get("file") else ""
    return f"{str(x.get('severity') or 'minor').title()}: {x.get('note')}{where}"


class Stage:
    def __init__(self, repo: Path, data: dict):
        self.repo = Path(repo)
        self.data = data

    def __getattr__(self, k):
        data = self.__dict__.get("data") or {}
        if k in data:
            return data[k]
        raise AttributeError(k)

    @property
    def rel(self) -> str:
        return f".semipilot/{STAGES}/{self.data['id']}"

    @property
    def dir(self) -> Path:
        return self.repo / self.rel

    @property
    def live(self) -> Path:
        return self.repo / ".semipilot" / "runs" / f"stage-{self.data['id']}.json"

    @property
    def url(self) -> str:
        return (self.data.get("mr") or {}).get("url") or ""

    def save(self) -> None:
        global _counted
        now = spent()
        self.data["cost"], _counted = round(float(self.data.get("cost") or 0) + now - _counted, 4), now
        self.data["rev"] = int(self.data.get("rev", 0)) + 1
        self.live.parent.mkdir(parents=True, exist_ok=True)
        self.live.write_text(json.dumps(self.data, indent=2) + "\n", encoding="utf-8")

    def write(self) -> None:
        self.save()
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "stage.json").write_text(record.dump(self.data), encoding="utf-8")

    def this_round(self) -> list[dict]:
        """The changes of the current round (1 = the stage itself, 2 and up = corrections to its open request)."""
        return [c for c in self.data["changes"] if c.get("round", 1) == int(self.data["round"])]

    def todo(self) -> list[dict]:
        return [c for c in self.this_round() if c["status"] != "done"]

    def built(self) -> list[dict]:
        return [c for c in self.data["changes"] if c["status"] == "done"]

    def left(self) -> list[dict]:
        built = {c["id"] for c in self.built()}  # stuck in one round and built in a later one: built
        return [c for c in self.data["changes"] if c["status"] in ("stuck", "skipped") and c["id"] not in built]


def _read_json(text: Optional[str]) -> Optional[dict]:
    try:
        d = json.loads(text) if text else None
    except ValueError:
        return None
    return d if isinstance(d, dict) and d.get("id") else None


def load(repo: Path, sid: str, ref: Optional[str] = None) -> Optional[Stage]:
    """The stage's newest state: the live file, else the committed one (in the checkout, or at `ref`)."""
    rel = f".semipilot/{STAGES}/{sid}/stage.json"
    live = Path(repo) / ".semipilot" / "runs" / f"stage-{sid}.json"
    found = [_read_json(p.read_text(encoding="utf-8")) for p in (live, Path(repo) / rel) if p.exists()]
    if ref:
        found.append(_read_json(Git(repo).show_file(ref, rel)))
    found = [d for d in found if d]
    return Stage(repo, max(found, key=lambda d: int(d.get("rev", 0)))) if found else None


def stage_ids(repo: Path, ref: str) -> list[str]:
    """The stages committed at `ref`."""
    prefix = Git(repo).prefix
    code, out = _run_git(repo, "ls-tree", "-r", "--name-only", "--full-tree", ref, "--", f"{prefix}.semipilot/{STAGES}/")
    return sorted({l[len(prefix):].split("/")[2] for l in out.splitlines() if l.endswith("/stage.json")}) if code == 0 else []


def _title(t: str) -> str:
    return " ".join(str(t).lower().split())


def pending(repo: Path, ref: str) -> list[Stage]:
    """The merged stages that still have something open, newest first, each with only that in `left()` and `later`.

    Something a stage left is no longer open when a later stage continued it (`follows`), built the same change or one with
    that title, said that it takes it on (`covers`), or was started after a person took it off the list (`dropped`)."""
    done = sorted((s for s in (load(repo, i, ref=ref) for i in stage_ids(repo, ref)) if s),
                  key=lambda s: s.data.get("created", ""), reverse=True)
    followed, gone = {s.data.get("follows") for s in done}, {_title(t) for t in dismissed(repo)}
    ids, out = set(), []
    for s in done:  # `ids` and `gone` hold what this stage and the newer ones settled
        if s.id not in followed:
            open_ = {c["id"] for c in s.left() if c["id"] not in ids and _title(c["title"]) not in gone}
            data = {**s.data, "changes": [c for c in s.data["changes"] if c["status"] not in ("stuck", "skipped") or c["id"] in open_],
                    "later": [l for l in s.later if _title(l["title"]) not in gone]}
            if open_ or data["later"]:
                out.append(Stage(repo, data))
        ids |= {c["id"] for c in s.built()}
        gone |= {_title(t) for t in [c["title"] for c in s.built()] + (s.data.get("covers") or []) + (s.data.get("dropped") or [])}
    return out


def unfinished(repo: Path, ref: str) -> Optional[Stage]:
    """The newest merged stage that left something for later and was not followed up yet."""
    return next(iter(pending(repo, ref)), None)


def _dismissed_file(repo: Path) -> Path:
    return Layout(repo).runs / "dismissed.json"


def dismissed(repo: Path) -> set[str]:
    try:
        return {str(t).lower() for t in json.loads(_dismissed_file(repo).read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        return set()


def dismiss(repo: Path, title: str) -> bool:
    """Take something off the list (on this computer). False when it is not on it."""
    hit = next((i for i in backlog(repo) if i["title"].lower() == title.strip().lower()), None)
    if not hit:
        return False
    f = _dismissed_file(repo)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(sorted(dismissed(repo) | {hit["title"].lower()}), indent=1), encoding="utf-8")
    return True


def backlog(repo: Path, ref: str = "HEAD", but: Optional[str] = None) -> list[dict]:
    """Everything merged stages left for later and nobody took up yet, newest first: [{"title", "summary", "from", "left_over"}].
    The newest stage's items come first, because that is what `semipilot` offers after a merge. `but`: without this stage's."""
    seen, out = set(), []
    for s in (s for s in pending(repo, ref) if s.id != but):
        items = [{"title": c["title"], "summary": c.get("summary", ""), "left_over": c.get("reason") or "not built"} for c in s.left()]
        items += [{"title": l["title"], "summary": l.get("summary", ""), "left_over": ""} for l in s.later]
        for i in items:
            k = _title(i["title"])
            if k not in seen:
                seen.add(k)
                out.append({**i, "from": s.title})
    return out


def _alive(pid: str) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (ValueError, OSError):
        return False


# ------------------------------------------------------------------------------- the pilot
class Pilot:
    """Drives one stage at a time, from the request to the open draft request."""

    def __init__(self, repo: Path, cfg: dict, say: Callable = print, ask: Optional[Callable[[str], str]] = None,
                 sleep_fn=time.sleep, live: bool = False):
        """`live`: somebody follows in a chat (chat.py). What is asked then goes out as data (`asking`) instead of as a
        screen, and a question that comes up during the build is asked instead of leaving the change stuck."""
        self.repo = Path(repo).resolve()
        self.live, self.asking = live, {}
        self.say = say
        self._ask = ask
        self.not_look = ""     # why a change of the look turned out to be more
        self.pictured = False  # the person has seen the pictures already
        activity.outlook = lambda text: forecast.short(self.repo, text, time.time())
        self.sleep = sleep_fn
        self.git = Git(self.repo)
        self.lay = Layout(self.repo)
        if cfg.get("private") or (cfg.get("git") or {}).get("local_paths"):
            from .config import local_set
            self.git.local = local_set(self.repo, cfg)
        self.cfg = copy.deepcopy(cfg)
        self.scfg = self.cfg.get("stage") or {}
        self.cfg.setdefault("infra", {})["wait_for_quota"] = bool(self.scfg.get("wait_for_quota", True))
        for tier in (self.cfg.get("autonomy") or {}).get("tiers", {}).values():
            tier["task_review"] = False  # a stage never stops between its approval and its request
        self.cfg["_on_wait"] = self.on_wait
        self.cfg["_ready"] = self.settle
        if live:
            self.cfg.update(_say=self.say, _ask=self.ask_during_build)
        self.s: Optional[Stage] = None
        self._waited, self._t0 = 0.0, None

    # ------------------------------------------------------------------ talking
    def ask(self, prompt: str, kind: str = "question", **data) -> str:
        if self._ask is None:
            raise NeedsPerson(prompt.strip())
        self.asking = {"kind": kind, **data}
        return self._ask(prompt).strip()

    def ask_during_build(self, title: str, question: str) -> str:
        """An agent stopped with a question. Is something not running? Then that was it. Else the person answers."""
        if self.settle():
            return "What was missing is running now. Go on."
        t0 = time.monotonic()
        a = self.ask(f"\n{title} needs one answer: {question}\n> ", "blocked", title=title, question=question)
        self._waited += time.monotonic() - t0
        return "" if a.lower().rstrip(".!") in ("", "skip", "n", "no idea") else a

    # ------------------------------------------------------------------ what has to be running
    def settle(self) -> bool:
        """A check failed: is it because something is not running (`ready:`)? Starts it, or waits for the person. True when
        something was missing and is there now; False when nothing was missing."""
        if not ready.configured(self.cfg):
            return False
        names = list((self.cfg.get("environment") or {}).get("names") or {})
        before, told, missing = [os.environ.get(n) for n in names], [], False
        t0 = time.monotonic()
        while True:
            p = ready.problems(self.cfg, self.repo, say=lambda m: (told.append(m), self.say(m)))
            if not p:
                self._waited += time.monotonic() - t0 if missing else 0.0
                return missing or bool(told) or before != [os.environ.get(n) for n in names]
            missing = True
            if not self.live:  # nobody is watching a terminal for hours: pause, and say why
                raise HaltRun("not_ready", f"not yet: {p[0]['name']}. {p[0]['fix']}")
            if not self.wait_until_ready(p[0]):
                raise HaltRun("not_ready", f"not yet: {p[0]['name']}. {p[0]['fix']}")

    def wait_until_ready(self, p: dict) -> bool:
        a = self.ask(f"\nNot yet: {p['name']}.\n  {p['fix']}\nDone? [Y/n] ", "ready", **p)
        return a.lower().rstrip(".!") not in ("n", "no", "stop", "q", "quit", "later")

    def make_ready(self) -> bool:
        """Before the build: everything that has to be running is running. False when the person leaves it for later."""
        while True:
            p = ready.problems(self.cfg, self.repo, say=self.say)
            if not p:
                return True
            if not self.wait_until_ready(p[0]):
                return False

    def on_wait(self, until: dt.datetime) -> None:
        now = dt.datetime.now().astimezone()
        self._waited += max(0.0, (until - now).total_seconds())
        at = until.strftime("%H:%M" if until.date() == now.date() else "%a %H:%M")
        self.say(f"  Usage limit reached. Waiting; it continues by itself at about {at}.")
        notify(self.cfg, "semiPilot is waiting", f"Usage limit reached. It continues by itself at about {at}.")

    # ------------------------------------------------------------------ agents
    def runner(self, tier: str = "low") -> Runner:
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        r = Runner(self.cfg, self.lay.runs / f"stage-{stamp}", cwd=self.repo, sleep_fn=self.sleep)
        r.harness.tier = tier
        return r

    def prompt(self, name: str, **kw) -> str:
        kw.setdefault("instructions", f"`{instructions_file(self.repo, self.cfg)}`")
        kw.setdefault("knowledge", "" if not knowledge_layer_present(self.repo, self.cfg) else (
            "The repository has a knowledge layer: start from `docs/cards/_vocabulary.md` and the cards in `docs/cards/` (one "
            "per module: what it owns, its contracts and invariants) instead of searching the code."))
        return render_prompt(name, self.lay.custom_prompts, **kw)

    def answers(self) -> str:
        return "\n".join(f"- {q['q']} -> {q['a']}" for q in self.s.qa) or "(none)"

    def many_scenarios(self, c: dict) -> tuple[int, str]:
        """(how many new scenarios, when they are more than a low risk change should have; the reason the proposal gives)."""
        most = int((self.cfg.get("size") or {}).get("max_scenarios") or 0)
        ch = osm.find(self.repo, c["id"])
        if not most or not ch or c["risk"] in RISKY:
            return 0, ""
        new = [x for x in ch.scenarios(self.cfg["preflight"]["criterion_tag_regex"]) if x.operation == "ADDED"]
        f = ch.dir / "proposal.md"
        why = re.search(r"^[\s*-]*More scenarios\**:\**\s*(\S.*)$", f.read_text(encoding="utf-8"), re.MULTILINE) if f.exists() else None
        return (len(new), why.group(1).strip() if why else "") if len(new) > most else (0, "")

    def product(self) -> str:
        """The block that ties every change to what the product is for: the problem statement and the journey."""
        st = self.scfg
        docs = [(n, str(st.get(k) or "")) for n, k in (("problem statement", "problem_statement"), ("user journey", "journey"))]
        docs = [(n, p) for n, p in docs if p and (self.repo / p).is_file()]
        L = []
        if docs:
            L += ["What the product is for: read " + " and ".join(f"the {n} (`{p}`)" for n, p in docs) + " before you decide. "
                  "Every change must serve a need the problem statement names, and fit the journey: where the user reaches it from "
                  "and where they go next. A request the problem statement does not support, or a screen nobody can reach, is a "
                  "problem to raise, not to build quietly."]
        L += [x for x in [screens.words(self.repo, self.cfg)] if x]
        return "\n".join(L)

    # ------------------------------------------------------------------ finding where things stand
    def branch_for(self, sid: str) -> str:
        return str(self.scfg.get("branch") or "stage/{id}").format(id=sid)

    def active(self) -> Optional[Stage]:
        """The stage that is not merged yet: its branch exists and the base does not have it."""
        pattern = str(self.scfg.get("branch") or "stage/{id}")
        rx = re.compile("^" + re.escape(pattern).replace(re.escape("{id}"), "(?P<id>.+)") + "$")
        here, theirs = self.git.current_branch(), self.in_other_copies()
        for b in [here] + [x for x in self.git.local_branches(200) if x != here]:
            m = rx.match(b)
            if m and m.group("id") in theirs:
                continue  # all copies see all branches
            s = load(self.repo, m.group("id"), ref=b) if m else None
            if s and s.status != "dropped" and not self.is_merged(s, s.base):
                return s
        return None

    # ------------------------------------------------------------------ the project's other copies (copies.py)
    def in_other_copies(self) -> set[str]:
        """The stages another copy works on: it has their live file, and this one does not."""
        name = lambda f: f.name[len("stage-"):-len(".json")]  # noqa: E731
        mine = {name(f) for f in self.lay.runs.glob("stage-*.json")}
        return {name(f) for _, d in copies.others(self.repo) for f in Layout(d).runs.glob("stage-*.json")} - mine

    def elsewhere(self) -> list[tuple[int, Path, Stage]]:
        """The requests in the other copies that are not merged."""
        out = []
        for n, d in copies.others(self.repo):
            p = Pilot(d, self.cfg)
            s = p.active()
            if s and not any(self.is_merged(s, r) for r in [s.base, self.tracking(s.base)] if r):
                out.append((n, d, s))
        return out

    def tracking(self, base: str) -> Optional[str]:
        ref = f"refs/remotes/{self.remote}/{base}"
        return ref if _run_git(self.repo, "rev-parse", "--verify", "--quiet", ref)[0] == 0 else None

    def newest(self, base: str) -> str:
        """The base branch where it is furthest: a second copy never moves the local one."""
        ref = self.tracking(base)
        if not ref or _run_git(self.repo, "rev-parse", "-q", "--verify", f"refs/heads/{base}")[0] != 0:
            return ref or base
        return ref if self.git.is_ancestor(base, ref) else base

    def to_base(self, base: str, force: bool = False) -> None:
        """Leave the stage's branch. A branch can be checked out in one copy only, so a second one stands beside it."""
        extra = ["--force"] if force else []
        if copies.is_copy(self.repo):
            self.git.run("checkout", "-q", *extra, "--detach", self.newest(base))
        else:
            self.git.run("checkout", "-q", *extra, base)

    def files_of(self, d: Path, s: Stage) -> set[str]:
        """The code and specs a stage changes, as far as its tasks or its commits say. Not what every request touches."""
        out = set()
        for c in s.data["changes"]:
            ch = osm.find(d, c["id"], archived_ok=False) if c["status"] not in ("stuck", "skipped") else None
            if ch:
                plan, _ = taskplan.from_items(c["id"], [i for i in ch.task_items()], self.cfg["tests"]["patterns"])
                out |= {f for t in plan["tasks"] for f in t["expected_files"]}
                out |= {f"{osm.OPENSPEC_DIR}/specs/{f.parent.name}/spec.md" for f in ch.spec_files()}
        if s.built() or s.status == "building":
            base = _run_git(self.repo, "merge-base", s.branch, self.newest(s.base))[1].strip()
            out |= set(self.git.run("diff", "--name-only", "--relative", base, s.branch, check=False).splitlines()) if base else set()
        skip = (".semipilot/", f"{osm.CHANGES_DIR}/", "docs/", "harness-evals/", ".gitattributes")
        return {f for f in out if not f.startswith(skip)}

    def overlaps(self) -> list[dict]:
        """Requests in other copies that change the same files: [{"title", "copy", "files", "first"}]. `first`: that one has code already."""
        there = self.elsewhere()
        mine = self.files_of(self.repo, self.s) if there else set()
        out = []
        for n, d, o in there:
            both = sorted(mine & self.files_of(d, o))
            if both:
                out.append({"title": o.title, "copy": n, "files": both, "first": bool(o.built()) or o.status in ("building", "paused", "built", "open")})
        return out

    def overlap_text(self) -> str:
        """For the proposal: what the other request means for this one."""
        L = []
        for o in self.overlaps() if int(self.s.round) == 1 else []:
            files = ", ".join(f"`{f}`" for f in o["files"][:4]) + (f" and {len(o['files']) - 4} more" if len(o["files"]) > 4 else "")
            L.append(f'"{o["title"]}" (copy {o["copy"]}) changes the same files: {files}. '
                     + ("This one is built after that one is merged. You can approve it now." if o["first"] else
                        "Whichever you approve first is built first; the other one waits for its merge."))
        return " ".join(L)

    def wait_for_merge(self) -> bool:
        """Before the first line of code: wait while a request that changes the same files is not merged. True when it waited."""
        s, waited, told = self.s, False, ""
        if int(s.round) > 1 or s.status == "building" or any(c["status"] != "drafted" for c in s.this_round()):
            return False
        while True:
            self.remote_base(s.base)  # fetches
            first = [o for o in self.overlaps() if o["first"]]
            if not first:
                return waited
            waited, title = True, first[0]["title"]
            if told != title:
                self.say(f'Waiting: "{title}" changes the same files and is not merged yet. This one goes on by itself after the merge.')
                told = title
            with activity.Activity(f'waiting until "{title}" is merged'):
                self.sleep(float(copies.settings(self.cfg).get("poll_seconds") or 30))

    def catch_up(self, again: bool) -> bool:
        """With more than one copy the base moves while a request waits: bring it in before the code is written. `again`: this one
        waited for a request that changed the same files, so its specs are read once more. False when a person has to look."""
        s, ref = self.s, self.newest(self.s.base)
        if not copies.others(self.repo) or self.git.is_ancestor(ref, "HEAD"):
            return True
        self.need_clean()
        if _run_git(self.repo, "merge", "-q", "--no-edit", ref)[0] != 0:
            _run_git(self.repo, "merge", "--abort")
            if again:
                raise StageError(f"what was merged meanwhile does not fit together with the specs of this request. Merge {s.base} into {s.branch} "
                                 "yourself, or throw it away and ask again")
            return True
        for c in s.this_round():  # a plan that waited for its approval counts from here: the merged files are not its work
            p = self.progress(c["id"])
            if p and p.stop_reason == "plan_approval":
                p.base_commit = self.git.head()
                p.save(self.lay.progress(c["id"]))
        if self.git.status_paths():
            self.commit("up to date with " + s.base)
        if not again:
            return True
        self.say("The code changed while this waited. Reading the specs once more…")
        todo = s.todo()
        for c in todo:
            c["critic"] = None
        problems = self.draft_problems(todo) or self.criticise(todo)
        for c in todo:
            c["objection"] = problems.get(c["id"], "")
        if problems:
            s.data["status"] = "proposed"
        s.write()
        self.commit("read again after the merge")
        return not problems

    def checks(self, **kw):
        """The project's checks outside a build. They may use what a build in another copy is using: one after the other."""
        with copies.turn(self.repo, self.s.title if self.s else "", self.on_turn, self.sleep):
            return run_checks(self.cfg, self.repo, **kw)

    def on_turn(self, who: dict) -> None:
        self.say(f'Waiting: "{who.get("title") or "another request"}" is being built. Builds take turns; this one starts by itself.')
        if activity.on_change:
            activity.on_change("waiting for its turn")

    def is_merged(self, s: Stage, ref: str) -> bool:
        """The stage's folder only ever exists on its own branch, so finding it in the base proves the merge (a merge
        commit, a squash or a rebase alike). Private mode commits no folder: merged = merging again changes nothing."""
        if s.status != "open":
            return False
        if self.git.show_file(ref, f"{s.rel}/stage.json") is not None:
            return True
        if not self.cfg.get("private"):
            return False
        code, tree = _run_git(self.repo, "merge-tree", "--write-tree", ref, s.branch)
        return code == 0 and tree == _run_git(self.repo, "rev-parse", f"{ref}^{{tree}}")[1]

    @property
    def remote(self) -> str:
        return str(forge.forge_cfg(self.cfg).get("remote") or "origin")

    def remote_base(self, base: str) -> Optional[str]:
        """Fetch the base branch; its remote ref, or None without a remote (or when it cannot be reached)."""
        if not forge.remote_url(self.repo, self.remote):
            return None
        if _run_git(self.repo, "fetch", "-q", self.remote, base, timeout=60)[0] != 0:
            return None
        ref = f"refs/remotes/{self.remote}/{base}"
        return ref if _run_git(self.repo, "rev-parse", "--verify", "--quiet", ref)[0] == 0 else None

    def need_clean(self) -> None:
        dirty = self.git.status_paths()
        if dirty:
            raise StageError("you have uncommitted changes (" + ", ".join(dirty[:5]) + (" …" if len(dirty) > 5 else "")
                             + "). Commit or stash them first.")

    def to_branch(self, s: Stage) -> None:
        if self.git.current_branch() != s.branch:
            self.need_clean()
            self.git.checkout(s.branch)

    # ------------------------------------------------------------------ entry points
    def request(self, text: str) -> int:
        """`semipilot "what I want"`."""
        self.check_setup()
        s = self.s = self.active()
        if not s or (s.status == "open" and self.was_merged(s)):
            return self.start(text)
        picked = FIX.match(text.strip()) if s.status == "open" else None
        if picked:  # "fix 1 3" / "fix all": what the reviewer found, by the numbers the person was shown
            return self.fix(picked.group(1))
        if s.status == "open":
            if self.ask(f'Add this to the open request "{s.title}"? [Y/n] ', "confirm").lower().startswith("n"):
                self.say("Then merge that one first, or start it beside this one: `semipilot new \"…\"`.")
                return 3
            self.to_branch(s)
            s.data["round"] = int(s.round) + 1
            return self.shape(text, fix=True)
        if s.status in ("approved", "building", "paused", "built"):
            raise StageError(f'"{s.title}" is not finished: `semipilot` continues it, `semipilot --drop` throws it away.')
        if self.ask(f'"{s.title}" waits for your approval. Is this a change to it? [Y/n] ', "confirm").lower().startswith("n"):
            self.say("Approve it first (`semipilot`), or throw it away with `semipilot --drop`.")
            return 3
        self.to_branch(s)
        self.revise(text)
        return self.propose()

    def findings(self) -> list[dict]:
        """What the reviewer found in what is built, the serious ones first, numbered. Without those already sent back to be fixed."""
        sent, out = {k for keys in (self.s.data.get("sent_back") or {}).values() for k in keys}, []
        for c in self.s.built():
            f = self.sections() / f"{c['id']}.json"
            for i, x in enumerate(json.loads(f.read_text(encoding="utf-8")).get("findings") or [] if f.exists() else []):
                if f"{c['id']}:{i}" not in sent:
                    out.append({**x, "key": f"{c['id']}:{i}", "change": c["title"]})
        out.sort(key=lambda x: review_mod.SEVERITIES.index(x["severity"]) if x.get("severity") in review_mod.SEVERITIES else 9)
        return [{"n": n, **x} for n, x in enumerate(out, 1)]

    def fix(self, which: str) -> int:
        """The findings the person picked become a correction of the open request. Like any correction it is proposed first."""
        s, all_ = self.s, self.findings()
        if not all_:
            raise StageError("the reviewer found nothing that is still open. Say what to change in your own words.")
        want = {x["n"] for x in all_} if which.lower() == "all" else {int(n) for n in re.findall(r"\d+", which)}
        wrong = want - {x["n"] for x in all_}
        if wrong:
            raise StageError(f"there is no finding {', '.join(map(str, sorted(wrong)))}: they go from 1 to {len(all_)}")
        picked = [x for x in all_ if x["n"] in want]
        self.to_branch(s)
        s.data["round"] = int(s.round) + 1
        s.data["sent_back"] = {**(s.data.get("sent_back") or {}), str(s.round): [x["key"] for x in picked]}
        before = self.git.head()
        try:
            return self.shape("Fix these findings of the review, and nothing else:\n" + "\n".join(
                f"- {x['change']}: {finding_line(x)}" + (f" Suggested: {x['suggestion']}" if x.get("suggestion") else "")
                for x in picked), fix=True)
        finally:
            if s.status == "open" and self.git.head() == before:  # nothing came of it: they are open again
                s.data["sent_back"].pop(str(s.round), None)
                s.save()

    def go_on(self) -> int:
        """`semipilot` alone: the next step of the stage that is open, else the next stage."""
        s = self.s = self.active()
        if not s or (s.status == "open" and self.was_merged(s)):
            return self.next_stage()
        if s.status == "open":
            self.say(f"{s.title}: waits for your review.\n  {s.url or 'branch ' + s.branch}\n")
            self.say("Merge it, then run `semipilot` again.")
            self.say('Something wrong in it?  semipilot "what to change"')
            self.say_findings()
            return 0
        self.check_setup()
        if s.status in ("approved", "building", "paused"):
            return self.build()
        self.to_branch(s)
        if s.status == "built":
            return self.open_request()
        if s.status == "drafting":  # interrupted while it was written down
            self.draft("(none)", resume=True)
            self.ready()
        return self.propose()

    def was_merged(self, s: Stage) -> bool:
        """Is the open request merged? Then that branch is checked out and up to date: the default branch when the stage
        reached it (a stage started on a side branch that was merged on too), else the stage's own base."""
        main = changes_mod._base_branch(self.repo)
        for b in dict.fromkeys([main, s.base]):
            ref = self.remote_base(b)
            local = _run_git(self.repo, "rev-parse", "-q", "--verify", f"refs/heads/{b}")[0] == 0
            if (ref and self.is_merged(s, ref)) or (local and self.is_merged(s, b)):
                break
        else:
            return False
        if self.git.current_branch() != b:
            self.need_clean()
            self.to_base(b)
        if ref:
            _run_git(self.repo, "merge", "--ff-only", "-q", ref)
        self.say(f"{s.title}: merged.\n")
        return True

    def drop(self) -> int:
        s = self.s = self.active()
        if not s:
            self.say("Nothing to throw away.")
            return 0
        what = f'the correction to "{s.title}"' if self.correcting() else f'"{s.title}" and its branch {s.branch}'
        if not self.ask(f"Throw away {what}? [y/N] ", "drop").lower().startswith("y"):
            return 3
        return self.throw_away()

    def correcting(self) -> bool:
        return int(self.s.round) > 1 and self.s.status in ("drafting", "proposed", "approved")

    def throw_away(self) -> int:
        s = self.s
        if self.correcting():  # only the correction: the stage it corrects stays open
            for c in s.todo():
                shutil.rmtree(self.repo / osm.CHANGES_DIR / c["id"], ignore_errors=True)
            s.data["changes"] = [c for c in s.data["changes"] if c not in s.todo()]
            s.data["status"] = "open"
            (s.data.get("sent_back") or {}).pop(str(s.round), None)
            self.add_tags()
            s.write()
            self.commit("correction dropped")
            self.say(f"Gone. {s.title} is open as before: {s.url or s.branch}")
            return 0
        if self.git.current_branch() == s.branch:
            self.to_base(s.base, force=True)
        _run_git(self.repo, "branch", "-q", "-D", s.branch)
        s.data["status"] = "dropped"
        s.save()
        self.say("Gone." + (f" Close the request yourself: {s.url}" if s.url else ""))
        return 0

    def check_setup(self) -> None:
        """What would waste hours if it only came up during the build."""
        if not self.lay.config.exists():
            raise StageError("this project is not set up: run `semipilot init`")
        if not osm.project_has_openspec(self.repo):
            raise StageError("OpenSpec is not set up here: `npm i -g @fission-ai/openspec`, then `semipilot init`")
        if (self.cfg.get("openspec") or {}).get("validate", True) and not osm.cli_available(self.cfg):
            raise StageError("the OpenSpec CLI is not installed: `npm i -g @fission-ai/openspec`")
        try:
            h = get_harness(self.cfg)
        except UnknownHarnessError as e:
            raise StageError(str(e)) from e
        if shutil.which(h.executable[0]) is None:
            raise StageError(f"{h.label} is not installed: {h.install_hint}")
        checks = self.cfg.get("checks") or []
        if not checks or any(str(c.get("cmd", "")).lstrip().startswith("#") for c in checks):
            raise StageError("fill in `checks:` in .semipilot/config.yaml: they decide what done means")
        main = self.repo / instructions_file(self.repo, self.cfg)
        if not main.exists() or not _filled_text(main.read_text(encoding="utf-8")):
            raise StageError(f"fill in {main.name} (it still has TODO lines): every agent reads it first")

    # ------------------------------------------------------------------ a new stage
    def adoptable(self, text: str) -> Optional[str]:
        """The id of an OpenSpec change that is written and not built yet (`/openspec-propose` made it), when that is all the
        request names: `add-export`, or `build add-export`."""
        t = re.sub(r"^(build|implement|apply|go|run)\s+", "", text.strip().strip("`\"'"), flags=re.IGNORECASE).strip("`\"' ")
        ch = osm.find(self.repo, t, archived_ok=False) if osm.valid_id(t) else None
        return t if ch and (ch.proposal.strip() or ch.tasks_md.strip()) else None

    def start(self, text: str, follows: Optional[Stage] = None) -> int:
        cid = None if follows else self.adoptable(text)
        if cid:  # it may still be uncommitted, as /openspec-propose leaves it: only its own folder may be
            dirty = set(self.git.run("ls-files", "--others", "--exclude-standard").splitlines()
                        + self.git.run("diff", "--name-only", "HEAD").splitlines())
            others = sorted(p for p in dirty if p and not p.startswith(f"{osm.CHANGES_DIR}/{cid}/") and not self.git.is_local(p))
            if others:
                raise StageError("you have uncommitted changes outside the change (" + ", ".join(others[:5])
                                 + (" …" if len(others) > 5 else "") + "). Commit or stash them first.")
        else:
            self.need_clean()
        base = self.git.current_branch()
        if copies.is_copy(self.repo) and base == "HEAD":
            base = changes_mod._base_branch(self.repo)
            self.remote_base(base)
            self.to_base(base)
        if base == "HEAD":
            raise StageError("no branch is checked out: `git checkout main` first")
        main = changes_mod._base_branch(self.repo)
        if base != main and _run_git(self.repo, "rev-parse", "-q", "--verify", f"refs/heads/{main}")[0] == 0:
            if self.ask(f"\nYou are on `{base}`, not `{main}`. Start from `{base}`? [y/N] ", "confirm").lower() not in YES:
                self.say(f"Nothing started. `git checkout {main}`, then say it again.")
                return 3
        if _run_git(self.repo, "rev-parse", "-q", "--verify", "HEAD")[0] != 0:
            raise StageError("this repository has no commit yet: commit what is there first")
        ref = self.remote_base(base)
        if ref:
            _run_git(self.repo, "merge", "--ff-only", "-q", ref)
        issue = {}
        if ISSUE.fullmatch(text.strip()):
            try:
                got = forge.fetch_issue(self.cfg, self.repo, text.strip())
            except forge.ForgeError as e:
                raise StageError(f"cannot read the issue: {e}") from e
            text, issue = f"{got['title']}\n\n{got['body']}", {"number": got["number"], "url": got["url"]}
        context = ""
        if follows:
            built = ", ".join(f"{c['title']} ({c['id']})" for c in follows.built()) or "nothing"
            context = (f"This continues a bigger goal: <goal>{follows.goal[:4000]}</goal>\nThe last stage built: {built}. A change that "
                       "failed before may be proposed again under the same id, with what went wrong taken into account.")
        self.s = Stage(self.repo, {
            "id": "", "title": "", "kind": "stage", "request": text, "goal": follows.goal if follows else text, "context": context,
            "status": "scoping", "no": int(follows.no) + 1 if follows else 1, "follows": follows.id if follows else None,
            "base": base, "branch": "", "base_commit": self.git.head(), "round": 1, "why": "", "qa": [], "notes": [], "changes": [],
            "packages": [], "installed": [], "new_tags": [], "later": [], "mr": {}, "issue": issue, "minutes": 0.0,
            "covers": [], "dropped": sorted(dismissed(self.repo)),  # committed with the stage: off the list for everybody
            "created": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")})
        if cid:
            return self.adopt(cid)
        return self.shape(text)

    def adopt(self, cid: str) -> int:
        """A change written with OpenSpec (`/openspec-explore`, `/openspec-propose`) becomes a stage of one change: the same
        checks, critic, plan of a risky change, approval, build and request as a change semiPilot wrote itself."""
        s, ch = self.s, osm.find(self.repo, cid, archived_ok=False)
        tier = (ch.risk()[0] or "low").lower()
        risk = tier if tier in risk_mod.TIERS else "low"
        self.say(f"Taking over the OpenSpec change {cid}…")
        named = {_title(t) for t in ch.covers()} | {_title(ch.title())}
        s.data["covers"] = [i["title"] for i in backlog(self.repo) if _title(i["title"]) in named]
        s.data.update(adopted=cid, request=f"Build the OpenSpec change `{cid}` as it is written in {osm.CHANGES_DIR}/{cid}/.",
                      status="drafting", why="Written with OpenSpec; semiPilot checks and builds it.")
        self.name(ch.title())
        s.data["changes"] = [{"id": cid, "title": ch.title(), "kind": ch.kind(), "risk": risk, "risk_note": ch.risk()[1],
                              "summary": first_line(ch._section(ch.proposal, "Why"), 300),
                              "build": "light" if ch.interactive() and risk == "low" else "full", "needs": [], "round": 1,
                              "status": "drafted", "critic": None, "notes": []}]
        s.write()
        self.commit(f"propose {cid}")
        todo = s.todo()
        self.say("Checking it…")
        problems = self.draft_problems(todo) or self.criticise(todo)
        for c in todo:
            c["objection"] = problems.get(c["id"], "")
        s.write()
        self.commit("checked " + cid)
        self.ready()
        return self.propose()

    def next_stage(self) -> int:
        """After a merge: what the last stage left for later, or nothing."""
        s = unfinished(self.repo, "HEAD")
        if not s:
            self.say('Nothing to continue. Say what you want:  semipilot "…"')
            return 0
        rest = len(backlog(self.repo)) - len(s.later) - len(s.left())
        self.say("Next:")
        for c in s.left():
            self.say(f"  • {c['title']} (left over: {c.get('reason') or 'not built'})")
        for l in s.later:
            self.say(f"  • {l['title']}")
        if rest > 0:
            self.say(f"  (and {rest} more from earlier requests: `semipilot later` shows them all)")
        a = self.ask("\nStart that now?  y, or type what you want instead:  ", "next",
                     left=[c["title"] for c in s.left()], later=s.later, more=max(rest, 0))
        low = a.lower().rstrip(".!")
        if low in ("", "n", "no", "later", "q", "quit", "exit"):
            self.say("Nothing started. `semipilot` shows it again.")
            return 3
        if low not in YES:
            return self.request(a)
        self.check_setup()
        text = "\n".join([f"- {c['id']}: {c['title']}. {c.get('summary', '')} (an earlier attempt failed: {c.get('reason')})" for c in s.left()]
                         + [f"- {l['title']}: {l.get('summary', '')}" for l in s.later])
        return self.start("The next stage. What is left, in order:\n" + text, follows=s)

    # ------------------------------------------------------------------ scope and questions
    def shape(self, text: str, fix: bool = False) -> int:
        """From words to a proposal: scope, questions, drafts, critics, the risky plan. Then the approval."""
        s = self.s
        if fix:
            s.data["request"], s.data["qa"], s.data["why"] = text, [], ""
            s.data["context"] = (
                "This is a correction to a stage that is built and waits for review. It built: "
                + (", ".join(f"{c['title']} ({c['id']})" for c in s.built()) or s.title)
                + ". Those changes are archived: write new changes on top of what is there. Put nothing in `later`.")
        only = LOOK.fullmatch(text.strip())
        if only:  # the person said that it is only the look: nobody has to read the project to find that out
            text = s.data["request"] = only.group(1).strip()
            if looks.on(self.cfg):
                return self.look(text, first_line(text, 70), fix)
        self.say("Reading the project…")
        scope = self.scope(text)
        if scope["questions"]:
            again = self.ask_questions(scope["questions"])
            self.say("\nThanks. Working it out…")
            if again:
                scope = self.scope(text)
        if scope["kind"] == "edit":
            return self.edit(text, scope, fix)
        if scope["kind"] == "look":
            return self.propose_look(text, scope, fix)
        if not fix:
            self.name(scope["title"])
        self.take(scope)
        return self.propose()

    def name(self, title: str) -> None:
        """An id, a title and a branch for a new stage."""
        s, base, n = self.s, slug(title), 1
        sid, taken = base, set(stage_ids(self.repo, "HEAD"))
        while sid in taken or self.git.branch_exists(self.branch_for(sid)) or (self.lay.runs / f"stage-{sid}.json").exists():
            n += 1
            sid = f"{base}-{n}"
        s.data.update(id=sid, title=title, branch=self.branch_for(sid))
        self.git.create_branch(s.branch)

    def scope(self, text: str, feedback: str = "") -> dict:
        s = self.s
        esc = (self.cfg.get("autonomy") or {}).get("escalate") or {}
        limit = int(self.scfg.get("max_changes", 4))
        context = s.data.get("context") or ""
        if self.not_look:
            context += f"\n\n{self.not_look} So `kind` is `stage`."
        if feedback:
            context += ("\n\nYour proposal was:\n" + json.dumps(s.data.get("scope"), indent=2) + "\n\nThe person answered, and this "
                        f"outranks everything else:\n<answer>{feedback}</answer>\nChange the split only if their answer asks for it; keep "
                        "the ids of changes that stay. Ask no questions.")
        asked = self.lay.runs / "asked.json"  # the questions of a conversation that was cut off: they are paid for
        key = [text, context, self.git.head()]
        if not (s.qa or feedback) and asked.exists():
            old = json.loads(asked.read_text(encoding="utf-8"))
            if old.get("key") == key:
                return old["scope"]
        errors, r = "(none)", self.runner()
        listed = backlog(self.repo, but=s.follows)  # what `follows` left is in the request already
        per = size.lines_per_task(self.repo)
        for n in range(3):
            res = r.run("scoper", self.prompt(
                "stage-scope", look_lines=str(looks.settings(self.cfg).get("max_lines") or 0), request=text, context=context, max_changes=limit, max_lines=size.limit(self.cfg) or 1000, errors=errors,
                per_task=f"in this project a task came to about {per:.0f}" if per else "a task is often 80 to 150", answers=self.answers(),
                product=self.product(), max_later=int(self.scfg.get("max_later", 5)),
                backlog="\n".join(f"- {i['title']}: {i['summary']}" for i in listed) or "(nothing)",
                escalate=", ".join(f"`{p}`" for t in ("medium", "high") for p in (esc.get(t) or [])) or "(none)"), "scope")
            out = Runner.extract_json(res.text)
            problems = self.scope_problems(out, limit, answered=bool(s.qa) or bool(feedback), listed=[i["title"] for i in listed])
            if not problems and n < 2 and not feedback:  # the person's answer counts more, and a limit never stops a stage
                problems = self.scope_too_big(out)
            if not problems:
                asked.unlink(missing_ok=True)
                if out["questions"]:
                    asked.write_text(json.dumps({"key": key, "scope": out}, indent=2), encoding="utf-8")
                return out
            errors = "\n".join(f"- {p}" for p in problems)
        raise StageError("could not work out a stage from that. Say it differently, or smaller.\n" + errors)

    def scope_problems(self, o: Optional[dict], limit: int, answered: bool, listed: list[str] = ()) -> list[str]:
        """Check the scope and normalise it in place. [] = usable."""
        if not o:
            return ["no JSON object found in your answer"]
        o["kind"] = str(o.get("kind")).lower() if str(o.get("kind")).lower() in ("edit", "look") else "stage"
        if o["kind"] == "look" and (self.not_look or not looks.on(self.cfg)):
            return ["`kind` cannot be `look` here: answer with a `stage`"]
        o["title"] = " ".join(str(o.get("title") or "Stage").split())
        o["questions"] = [] if answered else [
            {"question": str(q["question"]).strip(), "default": str(q.get("default") or "no").strip(), "split": q.get("split") is not False,
             "options": [{"label": str(x["label"]).strip(), "why": str(x.get("why") or "").strip()}
                         for x in (q.get("options") if isinstance(q.get("options"), list) else []) if isinstance(x, dict) and x.get("label")][:3]}
            for q in (o.get("questions") or []) if isinstance(q, dict) and q.get("question")][:3]
        o["later"] = [{"title": str(l["title"]).strip(), "summary": str(l.get("summary") or "").strip()}
                      for l in (o.get("later") or []) if isinstance(l, dict) and l.get("title")]
        most = int(self.scfg.get("max_later", 5))
        if len(o["later"]) > most:
            return [f"{len(o['later'])} entries in `later`: at most {most}. Join what belongs together, and name the document that has the rest"]
        on = {_title(t): t for t in listed}
        o["covers"] = [str(t) for t in o.get("covers") or []]
        unknown = [t for t in o["covers"] if _title(t) not in on]
        if unknown:
            return [f"`covers` takes titles from the list, exactly as written there; not on it: {'; '.join(unknown)}"]
        o["covers"] = [on[_title(t)] for t in o["covers"]]
        o["packages"] = [str(p) for p in o.get("packages") or []]
        bad = [p for p in o["packages"] if not PACKAGE.match(p)]
        if bad:
            return [f"packages are names with an optional version, nothing else: {', '.join(bad)}"]
        if o["kind"] in ("edit", "look"):
            o["changes"] = []
            return []
        chs = [c for c in (o.get("changes") or []) if isinstance(c, dict)]
        if not chs:
            return ["a stage needs at least one change"]
        if len(chs) > limit:
            return [f"{len(chs)} changes: at most {limit} per stage, the rest goes into `later`"]
        out, seen = [], []
        for c in chs:
            cid = c["id"] = str(c.get("id") or "")
            if not osm.valid_id(cid) or cid in seen:
                out.append(f"change id {cid!r} must be unique: lowercase letters, digits and hyphens")
                continue
            if osm.archived_dir(self.repo, cid):
                out.append(f"{cid}: a change of that name is already built; use another id")
            c["risk"] = str(c.get("risk") or "low").lower()
            if c["risk"] not in risk_mod.TIERS:
                out.append(f"{cid}: risk must be low, medium or high")
            c["build"] = "light" if str(c.get("build")).lower() == "light" and c["risk"] == "low" else "full"
            c["needs"] = [str(n) for n in c.get("needs") or [] if not osm.archived_dir(self.repo, str(n))]  # built already: there
            unknown = [n for n in c["needs"] if n not in seen]
            if unknown:
                out.append(f"{cid}: needs {', '.join(unknown)}, which is not an earlier change of this stage")
            c["title"] = " ".join(str(c.get("title") or cid).split())
            c["lines"] = int(c["lines"]) if str(c.get("lines") or "").isdigit() else 0
            seen.append(cid)
        risky = [i for i, c in enumerate(chs) if c.get("risk") in RISKY]
        if len(risky) > 1:
            out.append("more than one change is medium or high risk: keep one, put it first, move the others to `later`")
        elif risky and risky[0] != 0:
            if chs[risky[0]]["needs"]:
                out.append(f"{chs[risky[0]]['id']} is risky, so it must come first and need nothing")
            else:
                chs.insert(0, chs.pop(risky[0]))
        o["changes"] = chs
        return out

    def scope_too_big(self, o: dict) -> list[str]:
        """The split has to fit into one request before anything is written down: that is when a smaller one costs nothing."""
        lines, most = [c.get("lines") or 0 for c in o["changes"]], size.limit(self.cfg)
        if not most or sum(lines) <= most:
            return []
        return [f"the changes come to about {sum(lines)} lines of code ({', '.join(str(x) for x in lines)}); one request has at most {most}. "
                + ("Keep the first ones that fit and move the others to `later`" if lines[0] <= most and len(lines) > 1 else
                   "Make the first change smaller: only the first part a person can use or a test can prove, and put the rest in `later`, in order")
                + ". Do not lower the numbers instead"]

    def ask_questions(self, questions: list[dict]) -> bool:
        """Ask them in plain lines. True when an answer changes the split (then the scope is made again); one that only changes
        what the specs say goes to the drafter as it is."""
        self.say(f"\n{len(questions)} question{'s' if len(questions) > 1 else ''} first (Enter = my suggestion):")
        differ = False
        for i, q in enumerate(questions, 1):
            a = self.ask(f"  {i}. {q['question']}  [{q['default']}]  ", "question", n=i, of=len(questions), question=q["question"],
                         suggestion=q["default"], options=q.get("options") or [])
            differ = differ or bool(a and a.lower() != q["default"].lower() and q.get("split", True))
            self.s.data["qa"].append({"q": q["question"], "a": a or q["default"]})
        return differ

    # ------------------------------------------------------------------ drafts, critics, the risky plan
    def take(self, scope: dict, feedback: str = "") -> None:
        """Make the stage match a scope: drafts for its changes, critics, the risky plan. Saved step by step."""
        s = self.s
        (self.lay.runs / "asked.json").unlink(missing_ok=True)
        old = {c["id"]: c for c in s.todo()}
        keep = [c for c in s.data["changes"] if c["id"] not in old]
        s.data.update(scope=scope, status="drafting", why=str(scope.get("why") or ""), packages=scope["packages"])
        if int(s.round) == 1:
            s.data["later"], s.data["covers"] = scope["later"], []
        s.data["covers"] = sorted({*(s.data.get("covers") or []), *(scope.get("covers") or [])})
        s.data["changes"] = keep + [
            {"id": c["id"], "title": c["title"], "kind": str(c.get("kind") or "feat"), "summary": str(c.get("summary") or ""),
             "risk": c["risk"], "risk_note": str(c.get("risk_note") or ""), "build": c["build"], "needs": c["needs"], "lines": c.get("lines") or 0,
             "round": int(s.round), "status": "drafted", "critic": (old.get(c["id"]) or {}).get("critic"),
             "notes": (old.get(c["id"]) or {}).get("notes") or []} for c in scope["changes"]]
        for cid in set(old) - {c["id"] for c in scope["changes"]}:
            shutil.rmtree(self.repo / osm.CHANGES_DIR / cid, ignore_errors=True)
        s.write()
        self.draft(feedback or "(none)")
        self.ready()

    def hashes(self, todo: list[dict]) -> dict:
        return {c["id"]: osm.find(self.repo, c["id"], archived_ok=False).content_hash() for c in todo}

    def draft(self, errors: str, resume: bool = False) -> None:
        """One agent writes the changes of this round; scripts check the files, a fresh critic each change. What is written
        is recorded before it is reviewed (`written`), so `resume` goes on with the review instead of paying for it twice."""
        s, todo = self.s, self.s.todo()
        for c in todo:
            self.unpark(c["id"])
            osm.new_change(self.cfg, self.repo, c["id"])
        names = ", ".join(c["title"] for c in todo)
        kept, cut = resume and bool(todo) and s.data.get("written") == self.hashes(todo), False
        if resume:
            errors = s.data.get("draft_errors") or errors
        self.say(f"Already written down: {names}" if kept else f"Writing it down: {names}…")
        r = self.runner("medium" if any(c["risk"] in RISKY for c in todo) else "low")
        left, may_shorten = max(1, int((self.cfg.get("budget") or {}).get("max_spec_critique_rounds") or 2)), errors == "(none)"
        while left:
            left -= 1
            if not kept:
                s.data.update(written={}, draft_errors=errors)
                s.save()
                self.write_drafts(r, todo, errors)
                many = {c["id"]: self.many_scenarios(c) for c in todo} if not cut else {}
                many = {cid: n for cid, (n, why) in many.items() if n and not why}
                if many:  # once, and not one of the critic's rounds: reading and building every one of them costs more than this call
                    cut, most = True, self.cfg["size"]["max_scenarios"]
                    self.say("The specs are long for a small change. Shortening them…")
                    self.write_drafts(r, todo, "\n\n".join(
                        f"### {cid}\n- {n} new scenarios; a low risk change has at most {most}. Join those that prove the same rule with other values, "
                        "drop what an existing spec or an existing test says already, and keep what a person would notice. Keep tasks.md in step. "
                        "When it really needs more, leave them and add one line to `## Risk` in proposal.md: `More scenarios: <why>`"
                        for cid, n in many.items()))
                s.data["written"] = self.hashes(todo)
                s.save()
            kept = False
            long = self.too_long(todo) if may_shorten and not s.data.get("adopted") else {}
            may_shorten = False
            if long:  # once, before a critic reads it, and it takes nothing from the rounds with the critic
                self.say("That is a lot for one request. Making it smaller…")
                left += 1
                errors = "\n\n".join(f"### {cid}\n{p}" for cid, p in long.items())
                continue
            problems = self.draft_problems(todo) or self.criticise(todo)
            for c in todo:
                c["objection"] = problems.get(c["id"], "")
            if not problems:
                break
            errors = "\n\n".join(f"### {cid}\n{p}" for cid, p in problems.items())
        s.write()
        self.commit("draft " + names)

    def write_drafts(self, r: Runner, todo: list[dict], errors: str) -> None:
        s = self.s
        folders = [f"{osm.CHANGES_DIR}/{c['id']}/" for c in todo]
        before = self.hashes(todo)
        base = self.commit("draft")  # an agent's stray edits can then be told from what was there
        shape = {"title": s.title, "changes": [{k: c.get(k) for k in ("id", "title", "kind", "summary", "risk", "risk_note", "build", "needs")}
                                              for c in todo]}
        res = r.run("drafter", self.prompt("stage-draft", request=s.request, context=s.data.get("context") or "", errors=errors,
                                           folders=", ".join(f"`{f}`" for f in folders), answers=self.answers(),
                                           ids=", ".join(f"`{c['id']}`" for c in todo), product=self.product(),
                                           scope=json.dumps(shape, indent=2),
                                           max_scenarios=(self.cfg.get("size") or {}).get("max_scenarios") or "as many as it needs",
                                           max_text=size.max_text(self.cfg, False) or 200, max_text_small=size.max_text(self.cfg, True) or 120,
                                           max_files=self.cfg["guardrails"]["max_expected_files_per_task"]), "draft")
        if self.git.current_branch() != s.branch:
            self.git.checkout(s.branch)
        stray = [f for f in self.git.changed_files(base)
                 if not any(f.startswith(d) for d in folders) or f"/{osm.SP_SUBDIR}/" in f]
        if stray:
            self.git.restore_paths(base, stray)
        for c in todo:
            if osm.find(self.repo, c["id"], archived_ok=False).content_hash() != before[c["id"]]:
                self.forget_run(c["id"])  # a plan for other words is no plan
        have = {_title(l["title"]) for l in s.later}
        moved = [{"title": t.strip(" `*"), "summary": what.strip()} for t, what in re.findall(r"^LATER:\s*(.+?)\s*(?:::|—| - |: )\s*(.+)$", res.text or "", re.MULTILINE)]
        if int(s.round) == 1:
            s.data["later"] = [m for m in moved if _title(m["title"]) not in have] + s.later
        q = blocked_question(res.text)
        if q:
            asked = sum(1 for x in s.qa if x.get("from") == "drafter")
            if asked >= 2:
                raise StageError(f"the draft needs an answer: {q}\nSay it again with that in it.")
            a = self.ask(f"\nOne question before it is written down: {q}\n> ", "question", n=1, of=1, question=q, suggestion="",
                         options=[])
            s.data["qa"].append({"q": q, "a": a, "from": "drafter"})
            s.save()
            self.write_drafts(r, todo, errors)

    def written(self, c: dict) -> tuple[int, int]:
        """Lines of a change's text as a person sees them: (proposal, design and tasks; specs)."""
        ch = osm.find(self.repo, c["id"])
        if not ch:
            return 0, 0
        read = lambda f: size.text_lines(f.read_text(encoding="utf-8")) if f.exists() else 0  # noqa: E731
        return sum(read(ch.dir / n) for n in ("proposal.md", "design.md", "tasks.md")), sum(read(f) for f in ch.spec_files())

    def too_long(self, todo: list[dict]) -> dict:
        """Changes that are written down and clearly too much to review. change id -> what to do about it."""
        out = {}
        for c in todo:
            probs, big = [], size.split_first(self.repo, self.cfg, self.tasks(c), c["kind"] == "fix") if int(self.s.round) == 1 else None
            if big:
                probs.append(f"This is too much for one request: {big[0]}. Keep the first part that a person can use or a test can prove on its own, "
                             f"at most {big[1]} tasks, and take the rest out of the proposal, the specs, the design and the tasks. End your answer with "
                             "a line for each part you took out, in order: `LATER: <a few plain words>: <what it delivers>`")
            most, text = size.max_text(self.cfg, c["kind"] == "fix" or c["build"] == "light"), self.written(c)[0]
            if most and text > 1.5 * most:
                probs.append(f"Proposal, design and tasks have {text} lines together; at most {most}. Say everything once, where it belongs. Take out "
                             "what the specs say already, alternatives nobody would choose, and what the code shows. Keep every decision")
            if probs:
                out[c["id"]] = "\n".join(f"- {p}" for p in probs)
        return out

    # A change that was written down and not built waits on this computer: a request has only what was built.
    def parked(self, cid: str) -> Path:
        return self.lay.runs / "drafts" / cid

    def park(self) -> None:
        for c in self.s.left():
            d = osm.active_dir(self.repo, c["id"])
            if d is None or self.s.data.get("adopted") or self.git.show_file(self.s.base, self.lay.rel(d / "proposal.md")) is not None:
                continue  # a person saved it as a change of its own: it stays where it is
            shutil.rmtree(self.parked(c["id"]), ignore_errors=True)
            shutil.copytree(d, self.parked(c["id"]), ignore=shutil.ignore_patterns(osm.SP_SUBDIR))
            shutil.rmtree(d)

    def unpark(self, cid: str) -> None:
        if self.parked(cid).is_dir():
            if not (self.repo / osm.CHANGES_DIR / cid).exists():
                shutil.copytree(self.parked(cid), self.repo / osm.CHANGES_DIR / cid)
            shutil.rmtree(self.parked(cid), ignore_errors=True)

    def draft_problems(self, todo: list[dict]) -> dict:
        """What scripts see in the drafts. change id -> problems."""
        out = {}
        regex = self.cfg["preflight"]["criterion_tag_regex"]
        for c in todo:
            ch = osm.find(self.repo, c["id"], archived_ok=False)
            probs = osm.static_problems(ch, regex)
            if not ch.tasks_md.strip():
                probs.append("no tasks.md")
            tier = ch.risk()[0]
            if tier in risk_mod.TIERS and tier != c["risk"]:
                probs.append(f"## Risk says {tier}, the stage says {c['risk']}: use the stage's")
            if ch.interactive() != (c["build"] == "light"):
                probs.append("a light build needs the line `Delivery: interactive — <why>`" if c["build"] == "light" else
                             "a full build has no `Delivery:` line")
            if not probs and (self.cfg.get("openspec") or {}).get("validate", True):
                ok, text = osm.validate(self.cfg, self.repo, c["id"])
                if not ok:
                    probs.append(f"`openspec validate` failed:\n{text[-1500:]}")
            if probs:
                out[c["id"]] = "\n".join(f"- {p}" for p in probs)
        return out

    def criticise(self, todo: list[dict]) -> dict:
        """A fresh, read-only critic for every change whose text it has not approved yet. change id -> its objection."""
        out = {}
        for c in todo:
            ch = osm.find(self.repo, c["id"], archived_ok=False)
            if c.get("critic") == ch.content_hash():
                continue
            self.say(f"Reviewing: {c['title']}…")
            verdict, text, _ = changes_mod.critique(self.repo, self.cfg, c["id"], log=lambda *_: None, sleep_fn=self.sleep,
                                                    previous=c.get("last_objection") or "")
            if verdict == "APPROVED":
                c["critic"], c["notes"] = ch.content_hash(), self.critic_notes(text)
                c.pop("last_objection", None)
                self.s.save()
            else:
                out[c["id"]] = text or "the critic gave no verdict"
                c["last_objection"] = out[c["id"]][-4000:]
        return out

    def ready(self) -> None:
        """What the approval needs beyond the drafts: new knowledge tags and the plan of the risky change."""
        s = self.s
        self.add_tags()
        for c in s.todo():
            if c["risk"] in RISKY and not c.get("objection") and not self.has_plan(c["id"]):
                self.plan(c)
        for k in ("written", "draft_errors"):
            s.data.pop(k, None)
        s.data["status"] = "proposed"
        s.write()
        self.commit("proposal")

    def add_tags(self) -> None:
        """A change of a new area brings a new tag. It enters the closed vocabulary here, where a person approves it."""
        s = self.s
        vocab = self.repo / "docs" / "cards" / "_vocabulary.md"
        if not knowledge_layer_present(self.repo, self.cfg) or not vocab.exists():
            return
        text = vocab.read_text(encoding="utf-8")
        mine = {t for t in s.new_tags}
        text = "".join(l for l in text.splitlines(keepends=True) if not any(l.startswith(f"- `{t}`") for t in mine))
        known = set(re.findall(r"^- `([a-z0-9-]+)`", text, re.MULTILINE))
        s.data["new_tags"], lines = [], []
        for c in s.todo():
            ch = osm.find(self.repo, c["id"], archived_ok=False)
            for t in ch.tags():
                if re.fullmatch(r"[a-z0-9-]+", t) and t not in known:
                    known.add(t)
                    s.data["new_tags"].append(t)
                    lines.append(f"- `{t}` — {self.purpose(ch, t) or c['title']}")
        if lines:
            text = re.sub(r"^- `\{\{TODO.*\n", "", text, flags=re.MULTILINE)  # the template's example line
            head = re.search(r"^## Tags\s*$", text, re.MULTILINE)
            nxt = re.search(r"^## ", text[head.end():], re.MULTILINE) if head else None
            at = head.end() + nxt.start() if nxt else len(text)
            text = text[:at].rstrip() + "\n" + "\n".join(lines) + "\n" + ("\n" + text[at:] if at < len(text) else "")
        if text != vocab.read_text(encoding="utf-8"):
            vocab.write_text(text, encoding="utf-8")

    @staticmethod
    def purpose(ch, tag: str) -> str:
        for f in ch.spec_files():
            m = re.search(r"^## Purpose\s*\n+(.+?)(?:\n\s*\n|\Z)", f.read_text(encoding="utf-8"), re.MULTILINE | re.DOTALL) \
                if f.parent.name == tag else None
            if m:
                return " ".join(m.group(1).split())[:160]
        return ""

    def loop(self, cid: str, planning: bool = False) -> Loop:
        """The full build's engine, told that it works on the stage's branch."""
        s = self.s
        cfg = dict(self.cfg)
        cfg["_stage"] = {"id": s.id, "branch": s.branch, "base": s.base, "planning": planning}
        cfg["budget"] = dict(self.cfg["budget"])
        cfg["budget"]["wall_clock_seconds"] = max(60, min(self.seconds_left(), float(self.cfg["budget"]["wall_clock_seconds"])))
        return Loop(self.repo, cfg, cid, sleep_fn=self.sleep)

    def progress(self, cid: str) -> Optional[Progress]:
        p = self.lay.progress(cid)
        return Progress.load(p) if p.exists() else None

    def has_plan(self, cid: str) -> bool:
        p = self.progress(cid)
        return bool(p and p.stop_reason == "plan_approval" and self.lay.plan_json(cid).exists())

    def forget_run(self, cid: str) -> None:
        """Remove what an earlier plan, approval or run left in the change."""
        shutil.rmtree(self.repo / osm.CHANGES_DIR / cid / osm.SP_SUBDIR, ignore_errors=True)

    def plan(self, c: dict) -> None:
        self.say(f"Planning the risky part: {c['title']}…")
        feedback = ""
        for _ in range(4):
            self.forget_run(c["id"])
            self.s.write()
            self.commit("draft")
            loop = self.loop(c["id"], planning=True)
            try:
                reason = loop.plan_only(feedback)
            except PreflightError as e:
                raise StageError(str(e)) from e
            detail = loop.progress.stop_detail
            if reason == "plan_approval":
                c["risk"] = (loop.progress.risk or {}).get("effective") or c["risk"]
                return
            if reason in PAUSES:
                raise StageError(f"{detail}\nRun `semipilot` again when that is fixed.")
            if reason == "blocked" and "needs an answer:" in detail:
                q = detail.split("needs an answer:", 1)[1].strip()
                a = self.ask(f"\nThe plan needs one answer: {q}\n> ", "question", n=1, of=1, question=q, suggestion="", options=[])
                self.s.data["qa"].append({"q": q, "a": a})
                feedback = f"{feedback}\nThe person answered your question ({q}): {a}".strip()
                continue
            break
        c["objection"] = f"No plan passed its review: {detail}"

    # ------------------------------------------------------------------ propose and approve
    def propose(self) -> int:
        """Show the stage and take the answer: the only stop before the build."""
        s = self.s
        while True:
            c = self.retryable()
            if c:
                self.say(f"\n  Last time {c['title']} got stuck: {c.get('tried') or 'see ' + self.stuck_report(c['id'])}\n\n"
                         "  The plan, the tests and the finished tasks are kept.")
                a = self.ask("\nGo on from there?  y, new (plan it again), or type what to change:  ", "retry", title=c["title"],
                             why=c.get("tried") or "", report=self.stuck_report(c["id"]))
                low = a.lower().rstrip(".!")
                if low in YES:
                    return self.retry(c)
                if low in ("n", "no", "later", "q", "quit", "exit", ""):
                    self.say("Left as it is. `semipilot` asks again; `semipilot --drop` throws it away.")
                    return 3
                c.pop("kept", None)
                if low != "new":
                    self.revise(a)
                continue
            if s.status != "proposed" or any(c["risk"] in RISKY and not c.get("objection") and not self.has_plan(c["id"]) for c in s.todo()):
                self.ready()
            blocked = any(c.get("objection") for c in s.todo())
            missing = [] if blocked else ready.problems(self.cfg, self.repo, say=self.say)
            for line in [] if self.live else self.proposal(missing):
                self.say(line)
            a = self.ask("\nType what to change:  " if blocked else "\nApprove?  y, or type what to change:  ",
                         "objection" if blocked else "approve", **self.proposal_data(missing))
            low = a.lower().rstrip(".!")
            if low in YES and not blocked:
                return self.approve()
            if low in ("n", "no", "later", "q", "quit", "exit"):
                self.say("Left as it is. `semipilot` shows it again; `semipilot --drop` throws it away.")
                return 3
            if low == "drop":
                return self.throw_away()
            if low and low not in YES:
                self.revise(a)

    def stuck_report(self, cid: str) -> str:
        """What was tried, on this computer only: the reason is in the request, the rest is for whoever looks into it."""
        return self.lay.rel(self.lay.runs / f"stage-{self.s.id}-stuck" / f"{cid}.md")

    def retryable(self) -> Optional[dict]:
        """The one change that got stuck with a plan and tests, when its approved text is still the same."""
        todo = self.s.todo()
        if self.s.status != "proposed" or len(todo) != 1 or not todo[0].get("kept"):
            return None
        c = todo[0]
        same = c.get("critic") == osm.find(self.repo, c["id"], archived_ok=False).content_hash()
        return c if same and _run_git(self.repo, "cat-file", "-e", c["kept"] + "^{commit}")[0] == 0 else None

    def retry(self, c: dict) -> int:
        """Go on with the run that got stuck: same approval, same plan, same tests; unfinished tasks get new attempts."""
        self.need_clean()
        self.git.reset_hard(c.pop("kept"))
        c.pop("tried", None)
        c["status"] = "building"
        self.s.data["status"] = "paused"
        self.s.save()
        return self.build()

    def revise(self, feedback: str) -> None:
        s = self.s
        s.data["notes"].append(feedback)
        self.say("\nChanging it…")
        if s.data.get("adopted"):  # an OpenSpec change: the drafter corrects its files, the split stays one change
            self.draft(f"### The person's answer to the change (it outranks everything)\n{feedback}")
            self.ready()
            return
        scope = self.scope(s.request, feedback=feedback)
        if scope["kind"] != "stage":
            raise StageError("what is left is only " + ("an edit" if scope["kind"] == "edit" else "a change of the look")
                             + ": `semipilot --drop`, then ask for just that")
        self.take(scope, feedback=f"### The person's answer to your drafts (it outranks everything)\n{feedback}")

    @staticmethod
    def critic_notes(verdict: str) -> list[str]:
        """What the spec critic wants the person to know before they approve (*Notes for the reviewer* in its verdict)."""
        m = re.search(r"^Notes for the reviewer:[ \t]*(.*?)(?=\n\s*\n|^Scenarios\b|^→|\Z)", verdict, re.MULTILINE | re.DOTALL)
        lines = re.split(r"\n\s*[-*] |^[-*] ", "\n" + m.group(1)) if m else []
        out = [" ".join(re.sub(r"\*\*", "", l).split()) for l in lines]
        return [l for l in out if l and l.lower().rstrip(".") not in ("none", "-", "(none)", "n/a")]

    def proposal_data(self, missing: list[dict]) -> dict:
        """The proposal for a chat: everything the person decides on, and nothing to look up."""
        s, todo, regex = self.s, self.s.todo(), self.cfg["preflight"]["criterion_tag_regex"]
        return {"title": s.title, "why": s.why, "correction": int(s.round) > 1,
                "changes": [{"title": c["title"], "what": c.get("summary") or "", "risk": c["risk"], "risk_note": c["risk_note"],
                             "build": c["build"], "objection": c.get("objection") or "",
                             "true_when_done": [x.name for x in osm.find(self.repo, c["id"]).scenarios(regex)],
                             "reviewer_notes": c.get("notes") or [], "many_scenarios": self.say_many(c),
                             "tasks": [first_line(t.text, 140) for t in osm.find(self.repo, c["id"]).task_items()],
                             "folder": f"{osm.CHANGES_DIR}/{c['id']}/"} for c in todo],
                "packages": s.packages, "later": [l["title"] for l in s.later], "covers": s.data.get("covers") or [], "missing": missing,
                "overlap": self.overlap_text(), "too_big": self.too_big(), "expected": self.expected(), "openspec": bool(s.data.get("adopted"))}

    def say_many(self, c: dict) -> str:
        n, why = self.many_scenarios(c)
        return f"{n} new scenarios, which is a lot for a low risk change: " + (why or "it gives no reason") if n else ""

    def tasks(self, c: dict) -> int:
        ch = osm.find(self.repo, c["id"])
        return len(ch.task_items()) if ch else 0

    def expected(self) -> str:
        """The size of the request before anything is built."""
        todo = self.s.todo()
        words = [self.written(c) for c in todo]
        return size.expected(self.repo, sum(self.tasks(c) for c in todo), sum(c.get("lines") or 0 for c in todo),
                             sum(w[0] for w in words), sum(w[1] for w in words), all(c["kind"] == "fix" for c in todo))

    def too_big(self) -> str:
        """Before the build, when splitting costs nothing yet."""
        why = size.too_big(self.repo, self.cfg, sum(self.tasks(c) for c in self.s.todo()), all(c["kind"] == "fix" for c in self.s.todo()))
        if not why:
            return ""
        if self.s.data.get("adopted"):
            cid = self.s.todo()[0]["id"]
            return why + (f" To split it: do not approve, and in your agent's chat: /openspec-explore {cid}, \"split this into changes of at "
                          "most 6 tasks and save each as a change of its own\".")
        return why + " To make it smaller, answer: only the first useful part, the rest later."

    def proposal(self, missing: list[dict] = ()) -> list[str]:
        s, todo = self.s, self.s.todo()
        regex = self.cfg["preflight"]["criterion_tag_regex"]
        if int(s.round) == 1:
            total = int(s.no) + len(s.later)
            L = ["", f"Stage {s.no}" + (f" of {total}" if total > 1 else "") + f": {s.title}" if total > 1 else s.title]
        else:
            L = ["", f"Correction to {s.title}"]
        L += [f"  {s.why}"] if s.why else []
        L.append("")
        width = max(len(c["title"]) for c in todo)
        risks = [f"risky: {c['risk_note'] or c['risk']}" if c["risk"] in RISKY else "low risk" for c in todo]
        for i, (c, r) in enumerate(zip(todo, risks), 1):
            L.append(f"  {i}. {c['title']:<{width}}   {r:<{max(map(len, risks))}}   {c['build']} build")
        L += ["", "  What will be true when it is done:"]
        for c in todo:
            names = [x.name for x in osm.find(self.repo, c["id"]).scenarios(regex)]
            L += [f"    • {n}" for n in names[:6]]
            if len(names) > 6:
                L.append(f"    • and {len(names) - 6} more: {osm.CHANGES_DIR}/{c['id']}/specs/")
        for c in todo:
            if self.has_plan(c["id"]):
                L += ["", f"  The plan for the risky part ({c['title']}), from tasks.md:"]
                L += [f"    {first_line(t.text, 140)}" for t in osm.find(self.repo, c["id"]).task_items()]
                extra = self.lay.implementation_plan(c["id"])
                L.append(f"    Read it: {osm.CHANGES_DIR}/{c['id']}/tasks.md"
                         + (f" (files and interfaces per item: {self.lay.rel(extra)})" if extra.exists() else ""))
        L += ["", f"  New packages, installed when you approve: {', '.join(s.packages)}"] if s.packages else []
        L += ["", f"  New knowledge areas: {', '.join(s.new_tags)}"] if s.new_tags else []
        L += ["", "  Later: " + "; ".join(l["title"] for l in s.later)] if s.later and int(s.round) == 1 else []
        L += ["", "  Takes off the list: " + "; ".join(s.data["covers"])] if s.data.get("covers") else []
        notes = [n for c in todo for n in c.get("notes") or []]
        if notes:
            L += ["", "  The reviewer wants you to know:"] + [f"    • {n}" for n in notes]
        for c in todo:
            L += ["", f"  {c['title']}: {self.say_many(c)}"] if self.say_many(c) else []
        exp, big = self.expected(), self.too_big()
        L += ["", f"  {exp}"] if exp else []
        beside = self.overlap_text()
        L += ["", f"  {beside}"] if beside else []
        L += ["", f"  {big}"] if big else []
        for m in missing:
            L += ["", f"  Before it can build: {m['name']}. {m['fix']}"]
        for c in todo:
            if c.get("tried"):
                L += ["", f"  Last time {c['title']} got stuck: {c['tried']}"]
            if c.get("objection"):
                L += ["", f"  Not ready: {c['title']}. The reviewer still objects:"]
                L += [f"    {l}" for l in c["objection"].strip().splitlines()[:14] if l.strip()]
        return L

    def approve(self) -> int:
        s = self.s
        if not self.make_ready():
            self.say("Not started. `semipilot` shows the proposal again.")
            return 3
        for c in s.todo():
            try:
                changes_mod.approve(self.repo, self.cfg, c["id"], note="; ".join(s.notes)[:500])
            except changes_mod.ChangeError as e:
                raise StageError(f"{c['title']}: {e}") from e
        if s.packages:
            self.install(s.packages)
        s.data["new_tags"] = []  # approved: part of the vocabulary from now on
        s.data.update(status="approved", approved_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
        s.write()
        self.commit("approved")
        ok, errors, _ = self.checks()
        if not ok:
            self.say("\nYour checks fail before anything is built:\n" + "\n".join("  " + l for l in errors.splitlines()[-12:]))
            if not self.ask("\nEvery change would fail on that, unless this stage fixes it. Build anyway? [y/N] ", "checks",
                            output=errors.splitlines()[-12:]).lower().startswith("y"):
                self.say("Fix it on this branch and commit, then run `semipilot`.")
                return 3
        dirty = self.git.status_paths()
        if dirty:
            raise StageError("your checks leave files behind that git does not ignore (" + ", ".join(dirty[:5])
                             + "): add them to .gitignore and commit, then run `semipilot`")
        return self.build()

    def install(self, packages: list[str]) -> None:
        cmd = installer(self.repo)
        if not cmd:
            raise StageError(f"no npm, pnpm, yarn, bun, uv or poetry project found here: install {', '.join(packages)} yourself, commit, "
                             "then run `semipilot`")
        self.say(f"Installing {', '.join(packages)}…")
        r = subprocess.run([*cmd, *packages], cwd=self.repo, capture_output=True, text=True)
        if r.returncode != 0:
            raise StageError(f"`{' '.join([*cmd, *packages])}` failed:\n{(r.stderr or r.stdout)[-1200:]}")
        self.s.data["installed"] = self.s.installed + packages
        self.s.data["packages"] = []

    # ------------------------------------------------------------------ build
    def seconds_left(self) -> float:
        """Working time left in this stage; waiting for a usage limit does not count."""
        used = float(self.s.minutes) * 60
        if self._t0 is not None:
            used += max(0.0, time.monotonic() - self._t0 - self._waited)
        return float(self.scfg.get("max_hours", 12)) * 3600 - used

    def out_of_time(self) -> str:
        return (f"it has worked for {self.scfg.get('max_hours', 12):g} hours, the limit (`stage.max_hours` in "
                ".semipilot/config.yaml)")

    def build(self) -> int:
        """When it is this copy's turn. Waiting costs nothing but time."""
        s = self.s
        lock = self.lay.runs / "stage.lock"
        if lock.exists() and _alive(lock.read_text().strip()):
            self.say(f"{s.title}: being built in another terminal.")
            return 0
        try:
            while True:
                waited = self.wait_for_merge()
                with copies.turn(self.repo, s.title, self.on_turn, self.sleep):
                    if self.wait_needed():
                        continue  # while this one waited for its turn, the other one turned out to change the same files
                    fits = True
                    if s.status == "approved":
                        self.to_branch(s)
                        fits = self.catch_up(waited)
                    if fits:
                        code = self.build_now()
                break
        except KeyboardInterrupt:
            self.say("\nStopped while it waited. `semipilot` continues it.")
            return 2
        return (code if code is not None else self.finish()) if fits else self.propose()

    def wait_needed(self) -> bool:
        s = self.s
        fresh = int(s.round) == 1 and s.status == "approved" and all(c["status"] == "drafted" for c in s.this_round())
        return fresh and any(o["first"] for o in self.overlaps())

    def build_now(self) -> Optional[int]:
        """The building itself. None when everything is built, else the exit code."""
        s = self.s
        lock = self.lay.runs / "stage.lock"
        if lock.exists() and _alive(lock.read_text().strip()):
            self.say(f"{s.title}: being built in another terminal.")
            return 0
        if s.status != "building" or not self.git.status_paths():  # an interrupted attempt leaves its changes: keep them
            self.to_branch(s)
        if s.status == "paused" and self.seconds_left() < 60:
            s.data["minutes"] = 0.0  # you looked at it and continued: a new working day
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text(str(os.getpid()))
        awake = keep_awake(self.cfg)
        self._t0, self._waited = time.monotonic(), 0.0
        s.data["status"] = "building"
        s.save()
        self.say("\nBuilding. You can leave; I'll notify you when it is done or needs you.\n")
        try:
            self.settle()
            pause = self.build_all()
        except KeyboardInterrupt:
            pause = "stopped by you"
        except HaltRun as e:
            pause = e.detail or e.reason
        except (StageError, PreflightError, RuntimeError, OSError) as e:
            pause = str(e).strip() or type(e).__name__
        finally:
            s.data["minutes"] = round(float(s.minutes) + max(0.0, time.monotonic() - self._t0 - self._waited) / 60, 1)
            self._t0 = None
            lock.unlink(missing_ok=True)
            if awake:
                awake.terminate()
        if pause:
            s.data.update(status="paused", paused=pause)
            s.save()
            self.say(f"\nPaused: {pause}\nNothing is lost. `semipilot` continues it.")
            if pause != "stopped by you":
                notify(self.cfg, "semiPilot needs you", f"{s.title}: {first_line(pause, 150)}")
            return 2
        return None

    def build_all(self) -> Optional[str]:
        """Every change of this round, in order. Returns why the stage has to pause, or None."""
        s, total = self.s, len(self.s.this_round())
        for c in s.this_round():
            c["n"] = self.tasks(c) or c.get("n") or 1  # for the estimate
        s.save()
        ahead = forecast.lines(self.repo, fresh=True)
        if ahead:
            self.say("\n" + "\n".join(f"  {l}" for l in ahead) + "\n")
        for n, c in enumerate(s.this_round(), 1):
            at = f"[{n}/{total}] {c['title']}"
            if c["status"] in ("done", "stuck", "skipped"):
                continue
            missing = [x["title"] for x in s.this_round() if x["id"] in c["needs"] and x["status"] != "done"]
            if missing:
                c.update(status="skipped", reason=f"it needs {', '.join(missing)}")
                self.say(f"{at}: left out, {c['reason']}")
                s.save()
                continue
            full = self.request_is_full(c) if c["status"] != "building" else ""
            if full:
                c.update(status="skipped", reason=full)
                self.say(f"{at}: left out, {full}")
                s.save()
                continue
            if self.seconds_left() < 60:
                return self.out_of_time()
            self.say(at)
            if c["status"] != "building":
                self.need_clean()
                c.update(status="building", start=self.git.head())
                s.save()
            pause, problem = self.build_light(c) if c["build"] == "light" else self.build_full(c)
            if pause:
                return pause
            if problem:
                self.undo(c, problem)
                self.say(f"{at}: stuck, undone. {c['reason']}" + (f"\n      What was built is on the branch {c['kept_branch']}." if c.get("kept_branch") else ""))
            else:
                c.update(status="done", commit=self.git.head(), tasks=self.tasks(c), size=size.measure(self.repo, c["start"], "HEAD", self.cfg))
                _run_git(self.repo, "update-ref", "-d", f"refs/semipilot/kept/{c['id']}")  # an earlier try is of no use any more
                _run_git(self.repo, "branch", "-q", "-D", f"kept/{c['id']}")
                c.pop("kept_branch", None)
                self.say(f"{at}: done, {c['size']['read']:,} lines of code to read")
            s.save()
        return None

    def request_is_full(self, c: dict) -> str:
        """Why the next change belongs in a request of its own. The first one is always built, and so is a correction."""
        done, most = [x for x in self.s.this_round() if x["status"] == "done" and x.get("size")], size.limit(self.cfg)
        if not done or not most or int(self.s.round) > 1:
            return ""
        read, tasks = sum(x["size"]["read"] for x in done), sum(x.get("tasks") or 0 for x in done)
        more = round(read / tasks * self.tasks(c)) if tasks and self.tasks(c) else round(read / len(done))
        if read + more <= most:
            return ""
        return f"the request has {read:,} lines of code to read already, and one should stay below {most:,}. It comes next"

    def request_size(self) -> dict:
        base = _run_git(self.repo, "merge-base", "HEAD", self.newest(self.s.base))[1].strip()
        return size.measure(self.repo, base or self.s.base, "HEAD", self.cfg)

    def build_full(self, c: dict) -> tuple[Optional[str], Optional[str]]:
        """The loop on the stage's branch. (why to pause, why it is stuck)."""
        loop, p = self.loop(c["id"]), self.progress(c["id"])
        try:
            if p and p.stop_reason == "plan_approval":
                loop.accept_plan()
                c["start"] = self.git.head()
                self.s.save()
                reason = loop.resume()
            elif p and p.stop_reason == "completed":  # stopped between the build and its bookkeeping
                loop._load_for_gate(("completed",))
                reason = "completed"
            elif p and p.tasks and not p.run_id.startswith("preflight-"):
                reason = loop.resume()
            else:
                self.forget_plan_files(c["id"])
                reason = loop.run(skip_questions=True)
        except PreflightError as e:
            return None, str(e)
        p = loop.progress
        if reason in PAUSES:
            return (p.stop_detail or reason), None
        if reason == "budget_exhausted" and self.seconds_left() < 120:
            return self.out_of_time(), None
        if reason == "completed" and p.final_checks_passed is not False:
            c["verdict"] = (p.review or {}).get("verdict") or ""
            self.section(c, review_mod.mr_body(loop), review_mod.to_look_at(loop))
            return None, None
        if reason == "completed":
            tried = (p.final_repair or {}).get("failed")
            return None, ("it breaks an existing check: " + ", ".join(r["name"] for r in p.check_results if not r["passed"])
                          + (f". A repair did not work: {tried}" if tried else ""))
        if reason == "plan_approval":
            why = ", ".join((p.risk or {}).get("escalated_by") or []) or (p.risk or {}).get("effective", "")
            return None, f"it turned out to be risky ({why}), so its plan needs your approval"
        if reason == "completed_with_blocked":
            b = next(t for t in p.tasks if t["status"] == "blocked")
            part = "" if b["title"].lower() == c["title"].lower() else f"{b['title']}: "
            return None, part + b["blocked_reason"]
        return None, (p.stop_detail or reason)

    def forget_plan_files(self, cid: str) -> None:
        """A run that stopped while planning has nothing to continue: start it again from the approved change."""
        for p in (self.lay.progress(cid), self.lay.plan_json(cid), self.lay.report(cid), self.lay.decisions(cid),
                  self.lay.implementation_plan(cid), self.lay.rejection_log(cid)):
            p.unlink(missing_ok=True)
        self.commit("start over")

    def build_light(self, c: dict) -> tuple[Optional[str], Optional[str]]:
        """One agent builds the change; scripts and `verify` decide. Attempts build on each other; one commit at the end."""
        s, start = self.s, c["start"]
        ch = osm.find(self.repo, c["id"], archived_ok=False)
        loop, r, rules, errors = self.loop(c["id"]), self.runner(), guard.from_config(self.cfg), "(first attempt)"
        tasks_md = ch.rel(ch.dir / "tasks.md")
        for n in range(1, int(self.scfg.get("light_attempts", 3)) + 1):
            k = loop.kl_context()
            prompt = render_prompt("light-build", self.lay.custom_prompts, change=c["id"], rel=ch.rel(), errors=errors,
                                   instructions=loop.instructions()[1], knowledge=k["knowledge"], card_rule=k["card_rule"],
                                   look=screens.words(self.repo, self.cfg),
                                   checks="; ".join(f"`{str(x['cmd']).replace('{task_tests}', '').strip()}`" for x in self.cfg["checks"]))
            res = r.run("builder", prompt, f"{c['id']}-{n}")
            if self.git.current_branch() != s.branch:
                raise StageError(f"an agent switched the branch; `git checkout {s.branch}`, then `semipilot`")
            q = blocked_question(res.text)
            if q:
                a = self.ask_during_build(c["title"], q) if self.live else ""
                if a:
                    errors = f"You stopped and asked: {q}\nThe person answered, and this settles it: {a}"
                    continue
                return None, f"it needs an answer: {q}"
            spec = [f for f in self.git.changed_files(start) if f.startswith(osm.OPENSPEC_DIR + "/") and f != tasks_md]
            if spec:
                self.git.restore_paths(start, spec)
            changed = [f for f in self.git.changed_files(start) if not f.startswith(osm.OPENSPEC_DIR + "/")]
            found = guard.scan_change(rules, changed, self.git.added_lines(start, exclude=[osm.OPENSPEC_DIR + "/"])) if changed else []
            if found:
                return None, "protected: " + guard.describe(found)
            cards = loop.check_cards(last=True)
            if cards:
                errors = cards
                continue
            ch.tick([i.id for i in ch.task_items()])
            _run_git(self.repo, "reset", "-q", "--soft", start)
            self.git.commit(loop.commit_message(c["title"]), exclude=[])
            try:
                try:
                    v = changes_mod.verify(self.repo, self.cfg, c["id"], base=start, log=lambda *_: None)
                except changes_mod.ChangeError:
                    if not self.settle():  # something was not running: that is no attempt
                        raise
                    v = changes_mod.verify(self.repo, self.cfg, c["id"], base=start, log=lambda *_: None)
            except changes_mod.ChangeError as e:
                errors = str(e)
                if "high risk" in errors or "medium risk" in errors:
                    return None, f"it turned out to be risky: {first_line(errors)}"
                continue
            self.commit(f"verified {c['title']}")
            self.section(c, self.light_body(c, ch, v), {"files": changed[:12]})
            return None, None
        return None, errors or "no attempt worked"

    def light_body(self, c: dict, ch, v: dict) -> str:
        regex = self.cfg["preflight"]["criterion_tag_regex"]
        L = [f"## {c['title']}", "", "A light build: one agent, proven afterwards. Its tests were not locked before the code.", "",
             "### Verification", ""]
        L += [f"- [x] {x.name} — `{x.ref}` ({', '.join(v['check_refs'].get(x.ref) or [])})" for x in ch.scenarios(regex)]
        L += [""] + [f"- {r['name']}: {'pass' if r['passed'] else 'FAIL'} ({r['seconds']}s)" for r in v["checks"]]
        return "\n".join(L) + "\n"

    def sections(self) -> Path:
        return self.lay.runs / f"stage-{self.s.id}-sections"

    def section(self, c: dict, body: str, look: dict) -> None:
        """What the request says about one change, and what to look at first (kept out of the tree)."""
        self.sections().mkdir(parents=True, exist_ok=True)
        (self.sections() / f"{c['id']}.md").write_text(body, encoding="utf-8")
        (self.sections() / f"{c['id']}.json").write_text(json.dumps(look, indent=2), encoding="utf-8")

    def review_data(self) -> dict:
        """The finished stage for a chat: what was built, what to look at first, what was left out."""
        s = self.s
        built, found = [], self.findings()
        for c in s.built():
            f = self.sections() / f"{c['id']}.json"
            built.append({"title": c["title"], "risk": c["risk"], "verdict": c.get("verdict") or "", "note": c.get("note") or "",
                          **(json.loads(f.read_text(encoding="utf-8")) if f.exists() else {})})
        text, m = self.sections() / "mr-description.md", self.request_size()
        return {"title": s.title, "size": size.sentence(m), "size_over": size.over(m, self.cfg), "request": s.url, "branch": s.branch, "base": s.base, "built": built,
                "not_built": [{"title": c["title"], "why": c.get("reason"), **({"branch": c["kept_branch"]} if c.get("kept_branch") else {})}
                              for c in s.left()], "packages": s.installed,
                "later": [l["title"] for l in s.later] + [x["title"] for x in backlog(self.repo)
                                                          if x["title"].lower() not in {l["title"].lower() for l in s.later}],
                "findings": [{k: v for k, v in x.items() if k != "key"} for x in found],
                "findings_left_out": sum(c.get("findings_left_out") or 0 for c in built), "sent_back": sum(map(len, (s.data.get("sent_back") or {}).values())),
                "screens": s.data.get("screens") or {}, "looks": s.data.get("looks") or [],
                "minutes": s.minutes, "cost_usd_list_price": s.data.get("cost") or 0,
                "details": str(text.relative_to(self.repo)) if text.exists() else ""}

    def take_pictures(self) -> None:
        """Before the request opens: the finished screens, for the person to compare. Whatever goes wrong here is said and stops nothing."""
        s, head = self.s, self.git.head()
        if self.pictured:
            return
        try:
            base = _run_git(self.repo, "merge-base", head, self.newest(s.base))[1].strip() or s.base
            changed = self.git.run("diff", "--name-only", "--relative", base, head, check=False).splitlines()
            if not screens.wanted(self.cfg, changed):
                return
            self.say("Taking pictures of the screens…")
            out = self.lay.runs / f"stage-{s.id}-screens"
            shots, problem = screens.take(self.repo, self.cfg, out)
            left = self.git.changed_files(head)
            if left:  # the command wrote into the project
                self.git.restore_paths(head, left)
            s.data["screens"] = {"shots": shots, "problem": problem, **({"page": screens.page(self.repo, out, s.title, shots)} if shots else {})}
        except Exception as e:  # noqa: BLE001
            s.data["screens"] = {"shots": [], "problem": f"{type(e).__name__}: {e}"}
        s.save()

    def say_screens(self) -> None:
        x = self.s.data.get("screens") or {}
        if x.get("page"):
            self.say(f"\nLook at the {len(x['shots'])} screen(s) before you merge, next to how they should look:\n  {self.repo / x['page']}")
        if x.get("problem"):
            self.say(f"\nPictures of the screens: {x['problem']}. Look at the app yourself before you merge.")

    def say_findings(self) -> None:
        found = self.findings()
        if found:
            self.say(f"\nThe reviewer found {len(found)}. Nothing is fixed unless you say so:")
            for x in found:
                self.say(f"  {x['n']}. {finding_line(x)}")
            self.say('To fix some of them before you merge:  semipilot "fix 1 2"  (or "fix all")')

    def undo(self, c: dict, problem: str) -> None:
        """The branch goes back to where the change started. Its report is kept: it says what was tried."""
        rep = self.lay.report(c["id"])
        report = rep.read_text(encoding="utf-8") if rep.exists() else ""
        p = self.progress(c["id"])
        if c["build"] == "full" and p and p.tests_commit:  # the plan and the tests were paid for: `retry` goes on from them
            c["kept"] = self.git.head()
            _run_git(self.repo, "update-ref", f"refs/semipilot/kept/{c['id']}", c["kept"])
            if _run_git(self.repo, "branch", "-q", "-f", f"kept/{c['id']}", c["kept"])[0] == 0:  # the same, where a person finds it
                c["kept_branch"] = f"kept/{c['id']}"
        self.git.reset_hard(c["start"])
        self.forget_run(c["id"])
        f = self.repo / self.stuck_report(c["id"])
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f"# {c['title']}: not built\n\n{problem}\n\n{report}", encoding="utf-8")
        self.commit(f"undone {c['title']}")
        c.update(status="stuck", reason=telling(problem, 400) if "\n" in problem else problem[:400])

    # ------------------------------------------------------------------ finish
    def finish(self) -> int:
        s = self.s
        now = [c for c in s.this_round() if c["status"] == "done"]
        if not now:
            self.say("\nNothing could be built:")
            for c in s.this_round():
                self.say(f"  • {c['title']}: {c.get('reason')}")
                c.update(status="drafted", tried=c.pop("reason", ""), objection="")
            s.data["status"] = "proposed"
            s.write()
            self.commit("nothing could be built")
            self.say(f"\nWhat was tried: {self.lay.rel(self.lay.runs)}/stage-{s.id}-stuck/\nRun `semipilot` to change it and try again.")
            notify(self.cfg, "semiPilot is stuck", f"{s.title}: nothing could be built.")
            return 2
        self.park()
        self.archive(now)
        s.data["status"] = "built"
        s.write()
        self.commit("built")
        return self.open_request()

    def archive(self, built: list[dict]) -> None:
        """On the stage's branch, so the merge brings the code and the updated specs together."""
        from . import evals
        for c in built:
            if osm.active_dir(self.repo, c["id"]) is None:
                continue
            try:
                changes_mod.archive(self.repo, self.cfg, c["id"], log=lambda *_: None, on_branch=True)
            except changes_mod.ChangeError as e:
                c["note"] = f"its specs are not merged yet: {first_line(str(e))}"
                self.say(f"  {c['title']}: built, but {c['note']}")
                continue
            if (self.cfg.get("openspec") or {}).get("eval_on_archive", True) and not self.cfg.get("private"):
                try:  # an eval task is a by-product: never let it stop a stage
                    evals.from_change(self.repo, self.cfg, c["id"], hidden=False, log=lambda *_: None, copy=False)
                    _run_git(self.repo, "update-ref", f"refs/semipilot/eval/{c['id']}", c["start"])  # survives a squash merge
                except Exception:  # noqa: BLE001
                    pass

    def body(self) -> str:
        s, built, left = self.s, self.s.built(), self.s.left()
        m = self.request_size()
        L = [s.why or s.title, "", f"**To review:** {size.sentence(m)}", ""]
        L += [size.over(m, self.cfg), ""] if size.over(m, self.cfg) else []
        read_all = [c["title"] for c in built if c["risk"] == "high"]
        if read_all:
            L += [f"**Read every commit of {', '.join(read_all)}.** A mistake there is expensive, and tests would not show it.", ""]
        if built:
            L += ["| Change | Risk | Code to read | Build | Reviewer agent |", "|---|---|---|---|---|"]
            L += [f"| {c['title']} | {c['risk']} | {(str(c['size']['read']) + ' lines') if c.get('size') else '-'} | {c['build']} "
                  f"| {(c.get('verdict') or '-').replace('_', ' ')} |" for c in built]
        if left:
            L += ["", "**Not built** (undone: nothing of it is in this request)", ""]
            L += [f"- {c['title']}: {c.get('reason')}" for c in left]
        for x in s.data.get("looks") or []:
            L += ["", f"**Only the look: {x['title']}.** {x['what']}", "", f"{x['lines']} changed lines. One agent made it, without specs and without a "
                  "reviewer; the existing checks pass, and a person looked at it before it was kept."]
            L += [f"- Test that follows the new look: `{f}`" for f in x["tests"]] + [f"- Spec that follows the new look: `{f}`" for f in x["specs"]]
        L += [""] + [f"Note: {c['title']}: {c['note']}" for c in built if c.get("note")]
        if s.installed:
            L += ["", f"New packages: {', '.join(s.installed)}"]
        for c in built:
            p = self.sections() / f"{c['id']}.md"
            if p.exists():
                L += ["", "---", "", p.read_text(encoding="utf-8").strip()]
        if (s.issue or {}).get("number") and not left and not s.later:
            L += ["", f"Closes #{s.issue['number']}"]
        return "\n".join(L).strip() + "\n"

    def open_request(self) -> int:
        s = self.s
        rnd = s.this_round()
        done = sum(c["status"] == "done" for c in rnd)
        what = f"{s.title}: {done} of {len(rnd)} change{'s' if len(rnd) != 1 else ''} built, all checks pass." if rnd else f"{s.title}: done, all checks pass."
        s.save()
        if s.data.get("cost"):
            what += f" Worked {float(s.minutes):.0f} min, ${s.data['cost']:.2f} at list prices."
        url, problem = s.url, ""
        self.take_pictures()
        try:
            if url:
                forge.update_request(self.cfg, self.repo, s.branch, url, self.body(), self.sections())
            else:
                url = forge.open_request(self.cfg, self.repo, s.branch, s.base, s.title, self.body(), self.sections(), log=lambda *_: None)
        except forge.ForgeError as e:
            problem = first_line(str(e), 300)
        s.data["status"] = "open"
        s.data["mr"] = {"url": url} if url else {}
        s.write()
        self.commit("request open" if url else "ready")
        if url:
            _run_git(self.repo, "push", "-q", self.remote, s.branch, timeout=120)
        self.say(f"\n{what}\nTo review: {size.sentence(self.request_size())}")
        for c in s.left():
            self.say(f"  Not built: {c['title']} ({c.get('reason')})")
        self.say_screens()
        self.say_findings()
        if url and not problem:
            self.say(f"\nReview it, merge it, then run `semipilot`:\n  {url}")
        elif url:
            self.say(f"\nThe request could not be updated: {problem}\n  {url}")
        else:
            self.say(f"\nNo request was opened: {problem}\nReview and merge {s.branch} into {s.base} yourself, then run `semipilot`.")
        notify(self.cfg, "semiPilot is done", what + (f" {len(s.left())} not built." if s.left() else ""))
        return 0

    # ------------------------------------------------------------------ an edit: no change, no specs
    def edit(self, text: str, scope: dict, fix: bool) -> int:
        s, start = self.s, self.git.head()
        (self.lay.runs / "asked.json").unlink(missing_ok=True)
        self.say("A small edit. Doing it…")
        self.settle()  # your checks may need something that is not running
        r, errors, rules = self.runner(), "(none)", guard.from_config(self.cfg)
        for _ in range(2):
            res = r.run("builder", self.prompt("direct-edit", request=text, errors=errors), "edit")
            q, changed = blocked_question(res.text), self.git.changed_files(start)
            bad = guard.scan_change(rules, changed, self.git.added_lines(start)) if changed else []
            if q or bad or any(f.startswith(osm.OPENSPEC_DIR + "/") for f in changed):
                self.git.reset_hard(start)
                raise StageError(f"not done: {q or (guard.describe(bad) if bad else 'it touched openspec/')}")
            if not changed:
                self.say("Nothing needed changing. " + first_line(res.text))
                return 0
            ok, errors, _ = self.checks()
            if ok:
                break
        else:
            self.git.reset_hard(start)
            raise StageError("the edit breaks a check, so it was undone:\n" + "\n".join(errors.splitlines()[-8:]))
        self.git.run("add", "-N", "--", ".")
        diff = self.git.run("diff", "--no-color", "-U1", start).strip().splitlines()
        self.git.run("reset", "-q", "--", ".")
        for l in [""] + diff[:60] + ([f"… {len(diff) - 60} more lines"] if len(diff) > 60 else []):
            self.say("  " + l if l else "")
        if self.ask("\nKeep it? [Y/n] ", "keep", diff=diff[:60]).lower().startswith("n"):
            self.git.reset_hard(start)
            self.say("Undone.")
            return 0
        if not fix:
            self.name(scope["title"])
            s.data.update(kind="edit", why=first_line(res.text, 300))
        self.git.commit(f"fix: {scope['title'][:1].lower() + scope['title'][1:]}", exclude=[])
        s.data["status"] = "built"
        s.write()
        self.commit("edit")
        return self.open_request()

    # ------------------------------------------------------------------ only the look: no specs, the person's eyes decide
    def propose_look(self, text: str, scope: dict, fix: bool) -> int:
        """The scoper sees that it is only the look: semiPilot proposes the short way, the person decides."""
        why = first_line(str(scope.get("why") or ""), 300)
        self.say(f"\n{scope['title']}\n  This changes only how it looks{': ' + why if why else '.'}\n"
                 "  I propose the short way: no specs, one agent changes it, your checks run, and you look at it before it is kept.")
        a = self.ask("\nDo it the short way?  y, n (write specs first), or type what to change:  ", "short", title=scope["title"], why=why)
        low = a.lower().rstrip(".!")
        if low in YES or not low:
            return self.look(text, scope["title"], fix)
        if low in ("q", "quit", "exit", "later", "not now"):
            self.say("Nothing started.")
            return 3
        if low in ("n", "no", "specs", "write specs first"):
            self.not_look = "The person wants specs for this, although it changes only the look."
            return self.shape(text, fix)
        return self.shape(f"{text}\n\nAnd: {a}", fix)  # with that it may be more than the look

    def look(self, text: str, title: str, fix: bool) -> int:
        s, start = self.s, self.git.head()
        (self.lay.runs / "asked.json").unlink(missing_ok=True)
        self.say("Only the look. No specs needed, doing it…")
        try:
            self.settle()
            return self._look(text, title, fix, start)
        except BaseException:  # stopped, or nobody there to look: nothing half done stays in the project
            if self.git.head() == start:
                self.git.reset_hard(start)
            raise

    def _look(self, text: str, title: str, fix: bool, start: str) -> int:
        s, said, t0, waited = self.s, "", time.monotonic(), 0.0
        while True:
            got = self.make_look(text, said, start)
            if isinstance(got, str):  # more than the look: the normal way, and its approval comes before anything expensive
                self.git.reset_hard(start)
                self.not_look = f"It was tried as a change of the look only, and it is more than that: {got}."
                self.say(f"It is more than the look: {got}.\nSo it is done the normal way, with specs you approve.")
                return self.shape(text, fix)
            if not got["files"]:
                self.say("Nothing needed changing. " + got["what"])
                return 0
            shots = self.look_pictures(start)
            self.show_look(got, shots)
            wait = time.monotonic()
            a = self.ask_look(got, shots, start)
            waited += time.monotonic() - wait
            low = a.lower().rstrip(".!")
            if low in ("n", "no", "undo", "undo it", "drop"):
                self.git.reset_hard(start)
                self.say("Undone.")
                return 0
            if low in YES:
                break
            said = (said + "\n" if said else "") + f"- {a}"
            self.say("\nChanging it…")
        if not fix:
            self.name(title)
            s.data.update(kind="look", why=got["what"])
        s.data["looks"] = (s.data.get("looks") or []) + [{"title": title, "what": got["what"], "lines": got["lines"], "tests": got["tests"], "specs": got["specs"]}]
        s.data["screens"], self.pictured = shots, bool(shots)
        s.data["minutes"] = round(float(s.minutes) + (time.monotonic() - t0 - waited) / 60, 1)
        self.git.commit(f"style: {title[:1].lower() + title[1:]}", exclude=[])
        s.data["status"] = "built"
        s.write()
        self.commit("look")
        return self.open_request()

    def make_look(self, text: str, said: str, start: str):
        """One version that passes everything: {"files", "tests", "specs", "lines", "what", "diff", "test_diff"}. Or a str: why it is more than the look."""
        st, r, errors, branch, over = looks.settings(self.cfg), self.runner(), "(none)", self.git.current_branch(), []
        for _ in range(max(1, int(st.get("attempts") or 3))):
            res = r.run("builder", self.prompt("look-edit", request=text, said=said, errors=errors, max_lines=str(st["max_lines"]),
                                               look=screens.words(self.repo, self.cfg), product="", files=", ".join(f"`{f}`" for f in st["files"]),
                                               answers="Their answers:\n" + self.answers() if self.s.qa else ""), "look")
            if self.git.current_branch() != branch:
                raise StageError(f"an agent switched the branch; `git checkout {branch}`, then say it again")
            more = re.search(r"^\W*MORE THAN LOOK\W*:\s*(.+)", res.text or "", re.MULTILINE)
            if more:
                return more.group(1).strip().rstrip(".")[:300]
            q = blocked_question(res.text)
            if q:
                raise StageError(f"not done: {q}")
            got = self.judge_look(start)
            got["what"] = first_line(((res.text or "").strip().splitlines() or [""])[-1], 300)  # what it thought aloud comes before
            if not got["files"]:
                return got
            if got["bad"]:
                raise StageError(f"not done: {got['bad']}")
            over = got["over"]
            if over or got["problems"]:
                errors = "\n".join(f"- {p}" for p in over + got["problems"])
                continue
            ok, errors, _ = self.checks()
            if ok:
                return got
        if over:
            return "; ".join(over)
        raise StageError("the new look breaks a check, so it was undone:\n" + "\n".join(errors.splitlines()[-8:])
                         + '\nSay it differently, or without "look:" to do it the normal way.')

    def judge_look(self, start: str) -> dict:
        """What scripts see in the working tree, compared with `start`."""
        changed = self.git.changed_files(start)
        bad = guard.scan_change(guard.from_config(self.cfg), changed, self.git.added_lines(start)) if changed else []
        kinds, read = looks.sort_files(changed, self.cfg), lambda f: (self.repo / f).read_text(encoding="utf-8", errors="ignore") if (self.repo / f).is_file() else None  # noqa: E731
        was = lambda f: self.git.show_file(start, f)  # noqa: E731
        lines = sum(self.git.diff_lines(start, paths=kinds["code"])) if kinds["code"] else 0
        out = {"files": changed, "tests": kinds["tests"], "specs": kinds["specs"], "lines": lines, "bad": guard.describe(bad) if bad else "",
               "over": looks.more_than_look(kinds, lines, self.cfg, lambda f: was(f) or "", lambda f: read(f) or ""),
               "problems": [p for p in [looks.spec_problem(f, was(f), read(f)) for f in kinds["specs"]]
                            + [looks.test_problem(f, was(f), read(f)) for f in kinds["tests"]] if p]}
        if not (out["over"] or out["problems"] or bad):
            out["problems"] = [f"{f}: the old test passes with your change too, so it must stay as it was" for f in self.needless(kinds["tests"], start)]
        out.update(diff=self.diff_of(start, kinds["code"]), test_diff=self.diff_of(start, kinds["tests"] + kinds["specs"]), seen=self.contents(changed))
        return out

    def needless(self, tests: list[str], start: str) -> list[str]:
        """The changed tests whose old version passes with the new code. Those had no reason to change."""
        scoped = [c["name"] for c in self.cfg["checks"] if "{task_tests}" in str(c.get("cmd", ""))]
        out = []
        for f in tests if scoped else []:
            now = (self.repo / f).read_bytes()
            try:
                self.git.restore_paths(start, [f])
                if self.checks(only=scoped, task_tests=[f])[0]:
                    out.append(f)
            finally:
                (self.repo / f).write_bytes(now)
                self.git.run("reset", "-q", "--", f)
        return out

    def diff_of(self, start: str, files: list[str]) -> list[str]:
        if not files:
            return []
        self.git.run("add", "-N", "--", ".")
        try:
            return self.git.run("diff", "--no-color", "-U1", "--relative", start, "--", *files).strip().splitlines()
        finally:
            self.git.run("reset", "-q", "--", ".")

    def contents(self, files: list[str]) -> dict:
        return {f: (self.repo / f).read_bytes() if (self.repo / f).is_file() else None for f in files}

    def look_pictures(self, start: str) -> dict:
        """Like `take_pictures`, but before anything is committed."""
        before = self.git.changed_files(start)
        if not screens.wanted(self.cfg, before):
            return {}
        try:
            self.say("Taking pictures of the screens…")
            out = self.lay.runs / "look-screens"
            shots, problem = screens.take(self.repo, self.cfg, out)
            self.git.restore_paths(start, [f for f in self.git.changed_files(start) if f not in before])
            return {"shots": shots, "problem": problem, **({"page": screens.page(self.repo, out, "The new look", shots)} if shots else {})}
        except Exception as e:  # noqa: BLE001
            return {"shots": [], "problem": f"{type(e).__name__}: {e}"}

    def show_look(self, got: dict, shots: dict) -> None:
        if self.live:  # the chat shows it (chatshow.look)
            return
        self.say(f"\n{got['what']}\n{got['lines']} changed lines, all checks pass.\n")
        for l in got["diff"][:60] + ([f"… {len(got['diff']) - 60} more lines: git diff"] if len(got["diff"]) > 60 else []):
            self.say("  " + l)
        if got["test_diff"]:
            self.say("\nThese tests or specs said the old look and were changed. Read them:")
            for l in got["test_diff"][:120] + ([f"… {len(got['test_diff']) - 120} more lines: git diff"] if len(got["test_diff"]) > 120 else []):
                self.say("  " + l)
        if shots.get("page"):
            self.say(f"\nPictures: {self.repo / shots['page']}")
        self.say("\nLook at it in your app now. No test can tell whether it looks right.")

    def ask_look(self, got: dict, shots: dict, start: str) -> str:
        """The person's answer. A yes counts for what was checked: when files changed meanwhile, that is settled first."""
        note = ""
        while True:
            a = self.ask((f"\n{note}" if note else "") + "\nKeep it?  y, n (undo it), or type what to change:  ", "look", what=got["what"], lines=got["lines"],
                         files=got["files"], tests=got["tests"], specs=got["specs"], diff=got["diff"][:60], more=max(0, len(got["diff"]) - 60),
                         test_diff=got["test_diff"][:120], more_tests=max(0, len(got["test_diff"]) - 120), screens=shots, note=note)
            if not a:
                continue
            if a.lower().rstrip(".!") not in YES:
                return a
            extra = [f for f in self.git.changed_files(start) if f not in got["seen"]]
            if extra:  # `next dev` writes files of its own, or the person works on something else
                note = f"Other files changed while you looked: {', '.join(extra[:5])}. Undo or stash those first; they are not part of this."
                continue
            if self.contents(got["files"]) == got["seen"]:
                return a
            self.say("You changed something too. Checking it again…")
            new = self.judge_look(start)
            wrong = new["bad"] or "; ".join(new["over"] + new["problems"])
            if not wrong:
                ok, errors, _ = self.checks()
                wrong = "" if ok else "a check fails: " + " ".join(errors.splitlines()[-3:])[:400]
            if not wrong:
                got.update({k: v for k, v in new.items() if k != "what"})
                return a
            note = f"With your own changes it cannot be kept like this: {wrong}"

    def commit(self, what: str) -> str:
        """Commit the stage's own files (nothing in private mode: they stay local). Returns HEAD."""
        return self.git.commit(f"chore(stage): {what[:1].lower() + what[1:]}", exclude=[])


def status_lines(repo: Path, cfg: dict) -> list[str]:
    """What `semipilot status` says: the stage that is open, or what comes next, in every copy of the project."""
    there = copies.others(repo)
    if not there:
        return _status(repo, cfg)
    L = []
    for n, d in copies.all_(repo):
        L += [f"Copy {n}, {d}" + (" (you are here)" if d == Path(repo).resolve() else "") + ":"] + [f"  {l}" for l in _status(d, cfg)] + [""]
    return L[:-1]


def _status(repo: Path, cfg: dict) -> list[str]:
    s = Pilot(repo, cfg).active()
    if not s:
        rest = unfinished(repo, "HEAD")
        if rest:
            return ["Nothing is being built. Next, when you run `semipilot`:"] + \
                   [f"  • {x['title']}" for x in rest.left() + rest.later]
        return ['Nothing is being built. Say what you want:  semipilot "…"']
    words = {"drafting": "being worked out", "proposed": "waits for your approval", "approved": "approved, not built yet",
             "building": "being built", "paused": "paused", "built": "built, request not open yet", "open": "waits for your review"}
    state, lock = words.get(s.status, s.status), Path(repo) / ".semipilot" / "runs" / "stage.lock"
    running = lock.exists() and _alive(lock.read_text().strip())
    if s.status == "building" and not running:
        state = "interrupted"
    from .chat import alive
    if s.status == "approved" and alive(repo):
        state = "approved, waits for its turn"
    marks = {"done": "✓", "building": "…", "stuck": "✗", "skipped": "–"}
    L = [f"{s.title}: {state}"]
    for c in s.data["changes"]:
        L.append(f"  {marks.get(c['status'], '·')} {c['title']}" + (f"  ({c['reason']})" if c.get("reason") and c["status"] != "done" else ""))
    if s.status == "paused" and s.data.get("paused"):
        L.append(f"  {first_line(s.data['paused'])}")
    if running and s.status == "building":
        L += [f"  {l}" for l in forecast.lines(repo)[-1:]]
    if s.url:
        L.append(f"  {s.url}")
    if not running:
        L.append("Next: review and merge it, then `semipilot`." if s.status == "open" else "Next: `semipilot`.")
    return L
