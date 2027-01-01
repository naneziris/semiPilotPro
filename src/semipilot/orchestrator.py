"""The semipilot loop: plan → critique → locked tests → implement task by task → checks → report.

The orchestrator owns the loop. The agent never decides that work is done: done == all configured checks pass.
Humans sit at the front (the approved change, answered questions) and at the back (the report) — and, for a change
whose risk tier asks for it (risk.py), in the middle: one stop to approve the plan. After the last task a read-only
reviewer grades the diff against a rubric and the report opens with a review packet (review.py).

A change is an OpenSpec change (openspec.py): `openspec/changes/<id>/` holds the proposal, the spec deltas (one tagged
scenario per check), the design and the tasks. semipilot's files go to its `semipilot/` subfolder:
    approval.json                    the person's approval, pinned to a content hash
    open-questions.md                the planner's questions, answered inline by the person
    plan.json, implementation-plan.md    the accepted plan, for the loop and for people
    decisions.md                     assumptions the loop made (read these first)
    rejection-log.md                 critic rejections
    report.md                        the report
    implementation-progress.json     the checkpoint (resume / rollback)
and the per-call logs to `.semipilot/runs/<run_id>/` (untracked). Verified tasks tick their `tasks.md` boxes in the
task's own commit. stage.py drives several of these loops, one after another, on one branch.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import fnmatch
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Optional

from .config import (INSTRUCTION_CANDIDATES, Layout, instructions_file, kb_commands, knowledge_layer_present, local_set,
                     sync_excludes)
from . import forecast, guard
from . import openspec as openspec_mod
from . import ready as ready_mod
from . import review as review_mod
from . import risk as risk_mod
from . import screens
from . import taskplan
from . import usage as usage_mod
from .activity import Activity
from .harness import UnknownHarnessError, get_harness
from .runner import AGENT_UNAVAILABLE, OK, HaltRun, Runner

LEGACY_AGENT_UNAVAILABLE = "copilot_unavailable"  # stop reason written by v0.1
ROLE_FOR = {"planner-questions": "planner", "planner-plan": "planner", "plan-fidelity-critic": "plan-fidelity-critic",
            "plan-critic": "plan-critic", "reviewer": "reviewer"}
# Stop reasons that mean "a human has to look before the run goes on" (a risk tier's gate), not a failure.
HUMAN_GATES = ("plan_approval", "task_review")
TASK_HEADING = "# Your task"


class PreflightError(Exception):
    pass


class NeedsAnswers(Exception):
    """Raised when the planner has questions the human must answer before the run can start."""

    def __init__(self, path: Path, count: int):
        super().__init__(f"{count} open question(s) in {path}")
        self.path = path
        self.count = count


def state_dir(cfg: dict, repo: Path, run_id: str) -> Path:
    base = Path(os.path.expandvars(os.path.expanduser(cfg.get("state_dir", "~/.semipilot/state"))))
    d = base / repo.name / run_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def merge_denials(*parts: dict) -> dict:
    """Sum per-role permission-denial counts (one run can span several sessions: resume)."""
    out: dict = {}
    for part in parts:
        for role, d in (part or {}).items():
            o = out.setdefault(role, {"calls": 0, "denied": 0, "tools": []})
            o["calls"] += int(d.get("calls", 0))
            o["denied"] += int(d.get("denied", 0))
            o["tools"] = sorted(set(o["tools"]) | set(d.get("tools") or []))
    return out


# =============================================================================== git
class Git:
    """git, run from the project root. The project may be a subfolder of the repository (monorepo):
    every path in and out of this class is relative to the project, never to the git root."""

    def __init__(self, repo: Path, local=None):
        self.repo = Path(repo)
        self._prefix: Optional[str] = None
        # files that stay local (`private`, `git.local_paths`): invisible to the dirty/scope/diff checks, never
        # committed, kept through resets
        self.local = local

    def is_local(self, path: str) -> bool:
        return bool(self.local) and self.local.matches(path)

    @property
    def prefix(self) -> str:
        """Path of the project inside the repository ("" when they coincide, else e.g. "apps/api/")."""
        if self._prefix is None:
            self._prefix = self.run("rev-parse", "--show-prefix").strip()
        return self._prefix

    def status_paths(self, include_local: bool = False) -> list[str]:
        """Uncommitted paths (whole repository), relative to the project: `../x` for anything outside it.
        Local files (see `local`) are left out unless asked for."""
        return [p for p in self._status_paths() if include_local or not self.is_local(p)]

    def _status_paths(self) -> list[str]:
        out = []
        for l in self.run("status", "--porcelain").splitlines():
            if not l.strip():
                continue
            path = l[3:].split(" -> ")[-1]
            out.append(path[len(self.prefix):] if path.startswith(self.prefix) else os.path.relpath(path, self.prefix or "."))
        return out

    def run(self, *args: str, check: bool = True) -> str:
        r = subprocess.run(["git", *args], cwd=self.repo, capture_output=True, text=True)
        if check and r.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
        return r.stdout

    def current_branch(self) -> str:
        unborn = self.run("branch", "--show-current").strip()  # a repository without a commit has a branch, but no HEAD
        return unborn or self.run("rev-parse", "--abbrev-ref", "HEAD").strip()

    def head(self) -> str:
        return self.run("rev-parse", "HEAD").strip()

    def is_dirty(self) -> bool:
        return bool(self.status_paths())

    def branch_exists(self, name: str) -> bool:
        return subprocess.run(["git", "rev-parse", "--verify", "--quiet", name], cwd=self.repo,
                              capture_output=True).returncode == 0

    def create_branch(self, name: str) -> None:
        self.run("checkout", "-q", "-b", name)

    def show_file(self, ref: str, path: str) -> Optional[str]:
        """A project file's content at `ref`, or None when it does not exist there."""
        r = subprocess.run(["git", "show", f"{ref}:{self.prefix}{path}"], cwd=self.repo, capture_output=True, text=True)
        return r.stdout if r.returncode == 0 else None

    def diff_lines_between(self, a: str, b: str, path: str) -> tuple[int, int]:
        """Lines added and removed in one file between two commits."""
        p = self.run("diff", "--numstat", "--relative", a, b, "--", path, check=False).split("\t")
        return (int(p[0]), int(p[1])) if len(p) > 2 and p[0].isdigit() else (0, 1)

    def show_bytes(self, ref: str, path: str) -> Optional[bytes]:
        r = subprocess.run(["git", "show", f"{ref}:{self.prefix}{path}"], cwd=self.repo, capture_output=True)
        return r.stdout if r.returncode == 0 else None

    def is_ancestor(self, a: str, b: str) -> bool:
        return subprocess.run(["git", "merge-base", "--is-ancestor", a, b], cwd=self.repo, capture_output=True).returncode == 0

    def local_branches(self, limit: int = 100) -> list[str]:
        """Local branches, most recently committed first."""
        out = self.run("for-each-ref", "--sort=-committerdate", "--format=%(refname:short)", "refs/heads", check=False)
        return [b for b in out.splitlines() if b.strip()][:limit]

    def checkout(self, name: str) -> None:
        self.run("checkout", "-q", name)

    def changed_files(self, base: str, include_local: bool = False) -> list[str]:
        tracked = self.run("diff", "--name-only", "--relative", base).splitlines()
        untracked = self.run("ls-files", "--others", "--exclude-standard").splitlines()
        return sorted(set(f for f in tracked + untracked if f and (include_local or not self.is_local(f))))

    def diff_lines(self, base: str, paths: Optional[list[str]] = None, exclude: Optional[list[str]] = None) -> tuple[int, int]:
        self.run("add", "-N", "--", ".")
        args = ["diff", "--numstat", "--relative", base]
        if paths or exclude:
            args += ["--", *(paths or ["."]), *[f":(exclude){e.rstrip('/')}" for e in (exclude or [])]]
        out = self.run(*args)
        self.run("reset", "-q", "--", ".")
        add = rem = 0
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) >= 3 and self.is_local(parts[2]):
                continue
            if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                add += int(parts[0])
                rem += int(parts[1])
        return add, rem

    def added_lines(self, base: str, exclude: Optional[list[str]] = None) -> dict:
        """file → [(line number, text)] of every line added since `base` (untracked files included; binary files and
        local files left out)."""
        self.run("add", "-N", "--", ".")
        args = ["diff", "-U0", "--no-color", "--no-ext-diff", "--relative", base]
        if exclude:
            args += ["--", ".", *[f":(exclude){e.rstrip('/')}" for e in exclude]]
        try:
            out = self.run(*args)
        finally:
            self.run("reset", "-q", "--", ".")
        added: dict = {}
        current, n = None, 0
        for line in out.splitlines():
            if line.startswith("+++ "):
                path = line[4:].strip()
                current = path[2:] if path.startswith("b/") else (None if path == "/dev/null" else path)
                if current and self.is_local(current):
                    current = None
            elif line.startswith("@@"):
                m = re.search(r"\+(\d+)", line)
                n = int(m.group(1)) if m else 0
            elif current and line.startswith("+"):
                added.setdefault(current, []).append((n, line[1:]))
                n += 1
        return added

    def reset_hard(self, sha: str, preserve: Optional[list[str]] = None) -> list[str]:
        preserve = preserve or []
        discarded = [f for f in self.changed_files(sha) if not any(f == m or f.startswith(m) for m in preserve)]
        saved: dict[str, bytes] = {}
        for f in self.changed_files(sha, include_local=True):  # the user's local edits survive every reset
            if self.is_local(f) and (self.repo / f).is_file():
                saved[f] = (self.repo / f).read_bytes()
        for m in preserve:
            root = self.repo / m.rstrip("/")
            if root.is_file():
                saved[m] = root.read_bytes()
            elif root.is_dir():
                for p in root.rglob("*"):
                    if p.is_file():
                        saved[str(p.relative_to(self.repo))] = p.read_bytes()
        self.run("reset", "-q", "--hard", sha)
        self.run("clean", "-fdq", *[a for m in preserve for a in ("-e", m.rstrip("/"))])
        for m, data in saved.items():
            (self.repo / m).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / m).write_bytes(data)
        return discarded

    def restore_paths(self, sha: str, paths: list[str]) -> None:
        for p in paths:
            if subprocess.run(["git", "cat-file", "-e", f"{sha}:{self.prefix}{p}"], cwd=self.repo, capture_output=True).returncode == 0:
                self.run("checkout", sha, "--", p)
            else:
                (self.repo / p).unlink(missing_ok=True)

    def commit(self, message: str, exclude: list[str]) -> str:
        self.run("add", "-A", "--", ".")
        existing = [e for e in exclude if (self.repo / e.rstrip("/")).exists()]
        if existing:
            self.run("reset", "-q", "--", *[e.rstrip("/") for e in existing])
        staged_local = [f for f in self.run("diff", "--cached", "--name-only", "--relative").splitlines()
                        if f and self.is_local(f)]
        if staged_local:  # local files are never committed
            self.run("reset", "-q", "--", *staged_local)
        if not self.run("diff", "--cached", "--name-only").strip():
            return self.head()
        self.run("commit", "-q", "--no-verify", "-m", message)
        return self.head()

    def revert(self, sha: str, keep_head: Optional[list[str]] = None) -> bool:
        # `git revert` cannot skip hooks, so revert without committing and commit with --no-verify (the project's
        # pre-commit hook may reject intermediate states the loop is undoing; CI still checks the branch).
        # `keep_head`: files whose conflicts resolve to the current version (tasks.md: its ticks are re-rendered
        # from the checkpoint after a rollback, so neighbouring ticks of other tasks must not block the revert).
        subject = self.run("log", "-1", "--format=%s", sha).strip()
        r = subprocess.run(["git", "revert", "--no-edit", "--no-commit", sha], cwd=self.repo, capture_output=True, text=True)
        if r.returncode != 0:
            conflicted = [f for f in self.run("diff", "--name-only", "--diff-filter=U", "--relative", check=False).splitlines() if f]
            if conflicted and keep_head and all(f in keep_head for f in conflicted):
                self.run("checkout", "HEAD", "--", *conflicted)
                self.run("add", "--", *conflicted)
            else:
                subprocess.run(["git", "revert", "--abort"], cwd=self.repo, capture_output=True)
                return False
        self.run("commit", "-q", "--no-verify", "-m", f'Revert "{subject}"\n\nThis reverts commit {sha}.')
        return True

    def stat_between(self, a: str, b: str, exclude: Optional[list[str]] = None) -> dict:
        out = self.run("diff", "--numstat", "--relative", a, b, *(["--", "."] + [f":(exclude){e}" for e in exclude] if exclude else []))
        files, add, rem = 0, 0, 0
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) >= 2 and parts[0].isdigit():
                files += 1
                add += int(parts[0])
                rem += int(parts[1])
        return {"files": files, "added": add, "removed": rem}


# =============================================================================== plan validation
def load_schema() -> dict:
    return json.loads(resources.files("semipilot").joinpath("plan.schema.json").read_text(encoding="utf-8"))


def validate_plan(plan: dict, cfg: dict, criteria: Optional[list[dict]] = None, local=None,
                  items: Optional[list] = None, forbidden: Optional[list[str]] = None) -> list[str]:
    """Schema, sizing and coverage. `items`: the open tasks.md items of an OpenSpec change (each must be covered by
    some task's `covers`); `forbidden`: path prefixes no task may plan to change (the change's own files)."""
    errors: list[str] = []
    try:
        import jsonschema

        validator = jsonschema.Draft202012Validator  # jsonschema >= 4.0
    except (ImportError, AttributeError):  # not installed, or too old (e.g. 3.x shipped with an OS)
        validator = None
    if validator is not None:
        for e in validator(load_schema()).iter_errors(plan):
            errors.append(f"schema: {'/'.join(str(p) for p in e.absolute_path)}: {e.message}")
    else:
        if not isinstance(plan.get("tasks"), list) or not plan.get("feature"):
            errors.append("schema: plan must have 'feature' and 'tasks'")
    if errors:
        return errors
    g = cfg["guardrails"]
    tasks = plan["tasks"]
    ids = [t["id"] for t in tasks]
    if len(ids) != len(set(ids)):
        errors.append("duplicate task ids")
    idset = set(ids)
    for t in tasks:
        own = [f for f in t["expected_files"] if local is not None and local.is_user(f)]
        if own:
            errors.append(f"{t['id']}: expected_files include {', '.join(own)}, which the user keeps local "
                          "(git.local_paths) — plan without changing them, or answer BLOCKED: <which file and why>")
        bad = [f for f in t["expected_files"] for p in (forbidden or []) if f == p.rstrip("/") or f.startswith(p)]
        if bad:
            errors.append(f"{t['id']}: expected_files include {', '.join(bad)} — the OpenSpec change and the lasting "
                          "specs are not code: the loop never edits them (it ticks tasks.md itself)")
        if len(t["expected_files"]) > g["max_expected_files_per_task"]:
            errors.append(f"{t['id']}: {len(t['expected_files'])} expected_files > max {g['max_expected_files_per_task']}; split it")
        for d in t["depends_on"]:
            if d not in idset:
                errors.append(f"{t['id']}: depends on unknown task {d}")
            if d == t["id"]:
                errors.append(f"{t['id']}: depends on itself")
    try:
        topo_sort(tasks)
    except ValueError as e:
        errors.append(str(e))
    if criteria:
        refs = {c["ref"] for c in criteria}
        covered = {c for t in tasks for c in t["acceptance_checks"]}
        for ref in sorted(refs - covered):
            errors.append(f"acceptance criterion '{ref}' is not covered by any task")
        for t in tasks:
            for c in t["acceptance_checks"]:
                if c not in refs:
                    errors.append(f"{t['id']}: acceptance_check '{c}' does not match any [check: ...] tag of the change")
    if items is not None:
        known = {it.id for it in items}
        open_ids = [it.id for it in items if not it.done]
        covered = {c for t in tasks for c in t.get("covers") or []}
        for t in tasks:
            for c in t.get("covers") or []:
                if c not in known:
                    errors.append(f"{t['id']}: covers '{c}', which is not an item of tasks.md")
        for i in open_ids:
            if i not in covered:
                errors.append(f"tasks.md item {i} is not covered by any task (`covers`)")
    return errors


def topo_sort(tasks: list[dict]) -> list[dict]:
    by_id = {t["id"]: t for t in tasks}
    seen, out, stack = set(), [], set()

    def visit(t: dict) -> None:
        if t["id"] in seen:
            return
        if t["id"] in stack:
            raise ValueError(f"dependency cycle involving {t['id']}")
        stack.add(t["id"])
        for d in t["depends_on"]:
            if d in by_id:
                visit(by_id[d])
        stack.discard(t["id"])
        seen.add(t["id"])
        out.append(t)

    for t in tasks:
        visit(t)
    return out


# =============================================================================== spec + questions
def parse_frontmatter(text: str) -> dict:
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.DOTALL)
    if not m:
        return {}
    out = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            k, v = line.split(":", 1)
            v = v.strip()
            if not v.startswith(("'", '"')):
                v = re.sub(r"\s+#.*$", "", v)  # YAML comment: `status: approved   # set by the spec critic`
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def parse_acceptance_criteria(text: str, tag_regex: str) -> tuple[list[dict], list[str]]:
    """Criteria live under a heading containing 'acceptance'. Each must carry `[check: <ref>]`."""
    tag = re.compile(tag_regex, re.IGNORECASE)
    item = re.compile(r"^([-*]|\d+[.)])\s+")
    bodies: list[str] = []
    in_section = False
    current: Optional[list] = None  # lines of the list item being read; wrapped lines are joined to it
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#"):
            in_section = "acceptance" in line.lower()
            current = None
            continue
        if not in_section:
            continue
        if item.match(line):
            current = [item.sub("", line)]
            bodies.append(current)
        elif line and current is not None and raw[:1] in (" ", "\t"):
            current.append(line)  # an indented continuation of the previous criterion
        else:
            current = None
    criteria, untagged = [], []
    for parts in bodies:
        body = " ".join(parts)
        m = tag.search(body)
        if m:
            criteria.append({"text": tag.sub("", body).strip(), "ref": m.group("ref").strip()})
        else:
            untagged.append(body)
    return criteria, untagged


_Q_HEADING = re.compile(r"^##\s+Q\d+\b", re.MULTILINE)
_ANSWER = re.compile(r"^\s*[-*]?\s*\**Answer\**\s*:\s*(.*)$", re.IGNORECASE)


def parse_questions(text: str) -> tuple[int, int]:
    """Return (questions, answered). A question is a `## Q<n>` section; it is answered when its
    `Answer:` line has text after the colon (or on following lines before the next question)."""
    blocks = _Q_HEADING.split(text)[1:]
    answered = 0
    for b in blocks:
        lines = b.splitlines()
        for i, line in enumerate(lines):
            m = _ANSWER.match(line)
            if m:
                rest = m.group(1).strip() or " ".join(l.strip() for l in lines[i + 1:] if l.strip() and not l.strip().startswith("#"))
                if rest and rest.lower() not in ("todo", "tbd", "?", "(fill in)"):
                    answered += 1
                break
    return len(blocks), answered


def telling(output: Optional[str], limit: int = 300) -> str:
    """The line or two of a check's output that say what is wrong: the failing tests by name, else the first errors, else
    the first line with words in it."""
    lines = [l.strip() for l in str(output or "").splitlines() if not l.startswith("### ")]
    lines = [l for l in lines if re.search(r"[A-Za-z]{3}", re.sub(r"[=_\-]{4,}.*[=_\-]{4,}|^[.FEsx\s]+\[\s*\d+%\]", "", l))]
    tests = [m.group(1) for l in lines for m in [re.match(r"(?:FAILED|FAIL|×|✗|✕)\s+(?:\S+(?:::| > ))?(.+?)(?:\s+-\s.*|\s+\d+\s*ms)?$", l)] if m]
    if tests:
        tests = list(dict.fromkeys(tests))
        return ("failing: " + ", ".join(tests[:3]) + (f" and {len(tests) - 3} more" if len(tests) > 3 else ""))[:limit]
    errors = [l for l in lines if re.search(r"\b(error|exception|cannot|could not|not found|failed)\b", l, re.IGNORECASE)]
    return " ".join(" | ".join((errors or lines)[:2]).split())[:limit]


def blocked_question(text: str) -> Optional[str]:
    """The question when an agent's answer ends with `BLOCKED: <question>` (the assumptions protocol), else None."""
    lines = [l.strip() for l in (text or "").strip().splitlines() if l.strip()]
    if lines and lines[-1].upper().startswith("BLOCKED:"):
        return lines[-1].split(":", 1)[1].strip() or "(no question given)"
    return None


def _filled_text(text: str) -> bool:
    """An instructions file still holding template placeholders counts as empty."""
    if "{{TODO" in text:
        return False
    return not re.search(r"^\s*-\s*<[^>\n]+>\s*$", text, re.MULTILINE)


# =============================================================================== checks
def run_checks(cfg: dict, cwd: Path, only: Optional[list[str]] = None,
               task_tests: Optional[list[str]] = None) -> tuple[bool, str, list[dict]]:
    results, ok, errors = [], True, []
    tail = int(cfg.get("check_output_tail_lines", 200))
    for chk in cfg["checks"]:
        if only and chk["name"] not in only:
            continue
        cmd = str(chk["cmd"]).replace("{task_tests}", " ".join(task_tests or []))
        if cmd.lstrip().startswith("#"):
            continue
        t0 = time.monotonic()
        with Activity(f"running your check: {chk['name']}"):
            r = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True)
        passed = r.returncode == 0
        keep = int(cfg.get("check_output_keep_lines", 40))
        results.append({"name": chk["name"], "passed": passed, "seconds": round(time.monotonic() - t0, 1),
                        "cmd": cmd.strip(), "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                        **({"output": guard.redact(guard.from_config(cfg), trim_output(r.stdout + "\n" + r.stderr, keep, 8000))}
                           if keep > 0 else {})})
        if not passed:
            ok = False
            out = trim_output(r.stdout + "\n" + r.stderr, tail, int(cfg.get("check_output_max_bytes", 16000)))
            errors.append(f"### check `{chk['name']}` failed (`{cmd}`)\n" + out)
            break
    return ok, "\n\n".join(errors), results


_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")
MAX_LINE_CHARS = 2000


def trim_output(text: str, tail_lines: int, max_bytes: int) -> str:
    """The end of a check's output, small enough to go into the next prompt: colour codes stripped, very long lines
    (minified bundles, snapshot diffs) cut, at most `tail_lines` lines and `max_bytes` bytes — the end is kept,
    because that is where test runners print the failures and the summary."""
    lines = []
    for line in _ANSI.sub("", text).strip().splitlines()[-tail_lines:]:
        if len(line) > MAX_LINE_CHARS:
            line = line[:MAX_LINE_CHARS] + f" … [{len(line) - MAX_LINE_CHARS} more characters cut]"
        lines.append(line)
    out, size = [], 0
    for line in reversed(lines):
        size += len(line.encode("utf-8")) + 1
        if size > max_bytes and out:
            out.append(f"… [{len(lines) - len(out)} earlier lines cut to keep the prompt small]")
            break
        out.append(line)
    return "\n".join(reversed(out))


_NUM = re.compile(r"\b\d+\b")
_HEX = re.compile(r"\b0x[0-9a-fA-F]+\b")
_PATH = re.compile(r"(/[\w.\-]+)+")


def error_signature(errors: str) -> str:
    names = re.findall(r"(?:FAILED|ERROR|FAIL)[:\s]+([\w./\-:\[\]]+)", errors)
    first = ""
    for line in errors.splitlines():
        if re.search(r"error|failed|exception|assert", line, re.IGNORECASE):
            first = line.strip()
            break
    norm = " ".join(sorted(set(names))) + " | " + first
    norm = _HEX.sub("0x", norm)
    norm = _PATH.sub("/P", norm)
    norm = _NUM.sub("N", norm)
    return hashlib.sha1(norm.encode()).hexdigest()[:12]


def is_contract_error(errors: str, cfg: dict) -> bool:
    return any(re.search(p, errors) for p in cfg["tests"].get("contract_error_patterns", []))


# =============================================================================== test lock
# A line that names a test, in the languages semiPilot meets: `def test_x`, `it("x"`, `func TestX`, `t.Run("x"`, `@Test`,
# or a line that is only the name (a formatter puts a long one below its `it(`).
TEST_LINE = re.compile(r"""\b(?:def|fn|func|function|void|it|test|describe|context|scenario|Run)\b|^\s*[@"'`]""", re.IGNORECASE)

HAS_TEST = re.compile(r"""^\s*(?:async\s+)?def\s+test|^\s*(?:it|test|describe|context|specify|Deno\.test)\b\s*[.(]|\bfunc\s+Test|@Test\b|#\[test\]""", re.MULTILINE)


TEST_NAME = re.compile(r"(^|/)test_[^/]*$|[._](test|spec)\.[a-z]+$")


class TestLock:
    def __init__(self, repo: Path, patterns: list[str], helpers: list[str] = ()):
        self.repo = repo
        self.patterns = patterns
        self.helpers = list(helpers or [])
        self.checksums: dict[str, str] = {}

    def matches(self, path: str) -> bool:
        return any(fnmatch.fnmatch(path, p) or fnmatch.fnmatch(path, p.replace("**/", "")) for p in self.patterns)

    def is_helper(self, path: str) -> bool:
        """What test files share. It has no tests of its own, whatever words are in it."""
        return not TEST_NAME.search(path) and any(fnmatch.fnmatch(path, p) or fnmatch.fnmatch(path, p.replace("**/", "")) for p in self.helpers)

    def lock(self, files: Optional[list[str]] = None) -> None:
        files = files if files is not None else [
            str(p.relative_to(self.repo)) for p in self.repo.rglob("*")
            if p.is_file() and ".git" not in p.parts and self.matches(str(p.relative_to(self.repo)))
        ]
        self.checksums = {f: self._sha(f) for f in files if (self.repo / f).exists()}

    def _sha(self, f: str) -> str:
        return hashlib.sha256((self.repo / f).read_bytes()).hexdigest()

    def violations(self) -> list[str]:
        return [f for f, sha in self.checksums.items() if not (self.repo / f).exists() or self._sha(f) != sha]

    def to_json(self) -> dict:
        return dict(self.checksums)

    def from_json(self, d: dict) -> None:
        self.checksums = dict(d)


# =============================================================================== prompts
SPLIT_TESTS = """

## Your tests are written, but not one file per task

{files}

Each task is checked before the later ones exist, so the first task in such a file can never pass. Split these files now:
one new file per task (for example `App.<topic of the task>.test.tsx` next to `App.test.tsx`), this wins over the project's own
layout. Move the tests as they are, with the imports and helpers they need. A file that was in the repository before keeps
only its own tests. Change nothing else.
"""
EARLIER_TESTS = """

## Most of the tests exist already

This change was built before and got stuck; then its text was changed. The tests of that try are back in the tree:

{files}

- Scenarios that did not change: {same}. Leave their tests as they are, unless an interface above has another name now or one of
  the reasons below says that the test is wrong.
- Changed: {changed}. Correct their tests.
- New: {new}. Write their tests.
- Gone: {gone}. Remove their tests.

Why that try got stuck:
{why}

Do not write anything again that is right already. If one of these files is missing, write it.
"""
LEGACY_NAMES = {"plan-fidelity-critic": "spec-critic"}  # loop role/prompt names before 0.2.1


def _override(override_dir: Optional[Path], name: str) -> Optional[Path]:
    """A project override file, under the current name or the name it had before 0.2.1."""
    if not override_dir:
        return None
    for n in (name, LEGACY_NAMES.get(name)):
        if n and (override_dir / f"{n}.md").exists():
            return override_dir / f"{n}.md"
    return None


def load_prompt(name: str, override_dir: Optional[Path] = None) -> str:
    o = _override(override_dir, name)
    if o:
        return o.read_text(encoding="utf-8")
    return resources.files("semipilot").joinpath("prompts", f"{name}.md").read_text(encoding="utf-8")


def load_role(name: str, override_dir: Optional[Path] = None) -> str:
    o = _override(override_dir, name)
    if o:
        return o.read_text(encoding="utf-8")
    return resources.files("semipilot").joinpath("roles", f"{name}.md").read_text(encoding="utf-8")


class _Safe(dict):
    def __missing__(self, k):
        return "{" + k + "}"


def _fill(template: str, kw: dict) -> str:
    return template.format_map(_Safe(**{k: (v if isinstance(v, str) else json.dumps(v, indent=2)) for k, v in kw.items()}))


def render_prompt(name: str, override_dir: Optional[Path] = None, role: Optional[str] = None,
                  role_dir: Optional[Path] = None, **kw) -> str:
    """The text of one loop call. With a role, the role definition comes first and the task follows under
    `# Your task` — the same prompt on every harness, no harness-specific agent files involved."""
    task = _fill(load_prompt(name, override_dir), kw)
    if not role:
        return task
    return f"{_fill(load_role(role, role_dir), kw).rstrip()}\n\n---\n\n{TASK_HEADING}\n\n{task}"


# =============================================================================== progress
@dataclass
class Progress:
    run_id: str
    feature: str
    branch: str
    started_at: str
    base_commit: str
    tasks: list = field(default_factory=list)
    budget: dict = field(default_factory=lambda: {"iterations_used": 0, "elapsed_min": 0.0})
    stop_reason: Optional[str] = None
    stop_detail: str = ""
    test_lock: dict = field(default_factory=dict)
    tests_commit: Optional[str] = None
    critique: list = field(default_factory=list)
    infra: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)
    check_results: list = field(default_factory=list)
    final_checks_passed: Optional[bool] = None
    # ---- since 0.3
    base_branch: Optional[str] = None                 # the branch the run was started from (the MR's target)
    risk: dict = field(default_factory=dict)          # risk.assess(): declared / effective tier, gates
    plan_approval: dict = field(default_factory=dict)  # {"at", "plan_sha"} once a human approved the plan
    plan_feedback: str = ""                           # a human's `replan -m` text, handed to the planner once
    red_check: dict = field(default_factory=dict)     # task id → "red" | "green" | "skipped" (tests before the code)
    review: dict = field(default_factory=dict)        # the reviewer agent's normalised verdict (review.py)
    mr: dict = field(default_factory=dict)            # {"url", "at"} once `semipilot mr` opened one
    # ---- since 0.4
    plan_accepted_at: Optional[str] = None            # when the critics accepted the plan (metrics: plan → MR)
    replans: int = 0                                  # times a human sent the plan back (`semipilot replan`)
    denials: dict = field(default_factory=dict)       # role → tool calls the permission rules refused (Claude Code)
    protect: list = field(default_factory=list)       # findings of the change scan that stopped the run (guard.py)
    # ---- since 0.5
    openspec: dict = field(default_factory=dict)      # OpenSpec change: {"change", "hash", "initial_done": [ids]}
    # ---- since 0.6
    final_repair: dict = field(default_factory=dict)  # since 0.10.0: {"why", "files", "commit"}, or {"failed": why}
    test_repairs: list = field(default_factory=list)  # since 0.9.9: [{"task", "files", "why", "commit"}], wrong locked tests put right
    escalations: list = field(default_factory=list)   # [{"task", "attempt", "model", "effort", "why"}] (escalate_on_retry)

    @classmethod
    def load(cls, path: Path) -> "Progress":
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))

    @classmethod
    def from_dict(cls, data: dict) -> "Progress":
        known = {f for f in cls.__dataclass_fields__}  # a checkpoint from a newer semipilot may carry more
        return cls(**{k: v for k, v in data.items() if k in known})

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.__dict__, indent=2), encoding="utf-8")

    def task(self, tid: str) -> dict:
        return next(t for t in self.tasks if t["id"] == tid)


# =============================================================================== orchestrator
class Loop:
    def __init__(self, repo: Path, cfg: dict, feature: str, sleep_fn=time.sleep, now_fn=None):
        self.repo = Path(repo).resolve()
        self.cfg = cfg
        self.feature = feature
        self.lay = Layout(self.repo)
        self.private = bool(cfg.get("private"))
        self.git = Git(self.repo)
        if self.private or (cfg.get("git") or {}).get("local_paths"):
            try:
                sync_excludes(self.repo, cfg)
            except OSError:
                pass
            self.git.local = local_set(self.repo, cfg)
        self.sleep = sleep_fn
        self.now = now_fn or (lambda: dt.datetime.now(dt.timezone.utc))
        self.change = openspec_mod.find(self.repo, feature)  # None: no such change (the preflight says so)
        self.spec_path = self.lay.requirements(feature)
        self.questions_path = self.lay.open_questions(feature)
        self.decisions_path = self.lay.decisions(feature)
        self.rejections_path = self.lay.rejection_log(feature)
        self.progress_path = self.lay.progress(feature)
        self.report_path = self.lay.report(feature)
        self.spec_rel = self.lay.rel(self.lay.spec_root(feature)) + "/"
        self.questions_rel = self.lay.rel(self.questions_path)
        self.decisions_rel = self.lay.rel(self.decisions_path)
        self.kl = knowledge_layer_present(self.repo, cfg)
        self.kb_validate_cmd, self.kb_resolve_cmd = kb_commands(self.repo, cfg)
        self._resolved: Optional[str] = None
        self.runner: Optional[Runner] = None
        self.progress: Optional[Progress] = None
        self.plan: Optional[dict] = None
        self.lock = TestLock(self.repo, cfg["tests"]["patterns"], cfg["tests"].get("helpers"))
        self.t_start = time.monotonic()
        self._denials_base: dict = {}
        self.rules = guard.from_config(cfg)
        # A stage (stage.py) builds several changes one after another on its own branch: {"id", "branch", "base"}.
        self.stage: dict = dict(cfg.get("_stage") or {})

    # ------------------------------------------------------------------ helpers
    def log(self, msg: str) -> None:
        if self.stage:  # the stage speaks in plain lines; the engine's own go to a file, finished tasks to the screen
            f = self.lay.runs / f"stage-{self.stage['id']}.log"
            f.parent.mkdir(parents=True, exist_ok=True)
            with open(f, "a", encoding="utf-8") as out:
                out.write(f"[{self.now().astimezone().strftime('%Y-%m-%d %H:%M:%S')}] {self.feature}: {msg}\n")
            m = re.match(r"(T\d+) done ", msg)
            if m:
                line = f"      ✓ {next((t['title'] for t in self.progress.tasks if t['id'] == m.group(1)), m.group(1))}"
                ahead = forecast.short(self.repo)
                line += f" · {ahead}" if ahead else ""
                (self.cfg.get("_say") or (lambda l: print(l, flush=True)))(line)
            return
        print(f"[{self.now().astimezone().strftime('%H:%M:%S')}] {msg}", flush=True)

    # local files (git.local_paths): agents may read them, never change them
    def local_snapshot(self) -> dict:
        ls = self.git.local
        if not ls or not ls.user:
            return {}
        return {f: (self.repo / f).read_bytes() for f in ls.user_files()}

    def restore_local(self, snap: dict, who: str) -> list[str]:
        """Undo whatever an agent did to the user's local files; returns the files it touched."""
        if not self.git.local or not self.git.local.user:
            return []
        now = self.local_snapshot()
        touched = sorted(f for f in set(snap) | set(now) if snap.get(f) != now.get(f))
        for f in touched:
            if f in snap:
                (self.repo / f).parent.mkdir(parents=True, exist_ok=True)
                (self.repo / f).write_bytes(snap[f])
            else:
                (self.repo / f).unlink(missing_ok=True)
        if touched:
            self.log(f"{who} changed local file(s) {', '.join(touched)} — restored")
            if self.progress:
                self.progress.warnings.append(f"{who} changed local file(s), restored: {', '.join(touched)}")
        return touched

    def run_dir(self) -> Path:
        return self.lay.runs / self.progress.run_id

    def sdir(self) -> Path:
        return state_dir(self.cfg, self.repo, self.progress.run_id)

    def managed(self) -> list[str]:
        return self.lay.managed_paths(self.feature)

    def is_managed(self, path: str) -> bool:
        return any(path == m or path.startswith(m) for m in self.managed())

    def make_runner(self) -> Runner:
        previous = self.runner
        carried = self.runner.cost_usd if self.runner else 0.0  # preflight calls count toward the run's cost
        carried_roles = dict(self.runner.cost_by_role) if self.runner else {}
        self.runner = Runner(self.cfg, self.run_dir(), sleep_fn=self.sleep, cwd=self.repo,
                             reset_tree_fn=lambda: self.reset_tree("infra failure"))
        self.runner.cost_usd = carried
        self.runner.cost_by_role = carried_roles
        self.sync_tier()
        if previous is not None:
            self.runner.ledger = previous.ledger
            self.runner.denials = previous.denials
        return self.runner

    def sync_tier(self) -> None:
        """Tell the harness the change's risk tier (it picks `effort: auto` from it): the effective tier once the plan
        was assessed, else the declared one, else the default."""
        if not self.runner:
            return
        tier = (self.progress.risk or {}).get("effective") if self.progress else None
        if not tier:
            try:
                tier = risk_mod.declared_risk(parse_frontmatter(self.spec_text())) or risk_mod.default_risk(self.cfg)
            except Exception:  # noqa: BLE001 — a missing or broken spec is reported by the preflight, not here
                tier = "low"
        self.runner.harness.tier = tier

    def should_escalate(self, role: str, entry: dict, max_retries: int) -> Optional[str]:
        """Why this attempt runs escalated (None = it doesn't): once per task, on its last attempt or right after the
        same error came back twice (`escalate_on_retry`)."""
        esc = self.cfg.get("escalate_on_retry") or {}
        if not esc.get("enabled") or role not in (esc.get("roles") or []) or entry.get("escalated"):
            return None
        if entry.get("stuck"):
            return "the same error came back twice"
        if max_retries > 1 and entry["attempts"] >= max_retries:
            return "last attempt"
        return None

    def instructions(self) -> tuple[str, str]:
        """(main instructions file, the list of instruction files to name in prompts)."""
        main = instructions_file(self.repo, self.cfg)
        present = [c for c in (main, *INSTRUCTION_CANDIDATES) if (self.repo / c).exists()]
        present = list(dict.fromkeys(present)) or [main]
        return main, ", ".join(f"`{c}`" for c in present)

    def prompt(self, name: str, **kw) -> str:
        main, listed = self.instructions()
        kw.setdefault("instructions_file", f"`{main}`")
        kw.setdefault("instructions", listed)
        return render_prompt(name, self.lay.custom_prompts, role=ROLE_FOR.get(name), role_dir=self.lay.custom_roles, **kw)

    def guard_branch(self, who: str) -> None:
        """Agents may not switch branches (the deny rules say so); verify it after every writing call."""
        if self.progress and self.progress.branch and self.git.current_branch() != self.progress.branch:
            now = self.git.current_branch()
            try:
                self.git.checkout(self.progress.branch)
                back = f"switched back to {self.progress.branch}"
            except RuntimeError as e:
                back = f"could not switch back to {self.progress.branch} ({e}); do it by hand before `semipilot resume`"
            raise HaltRun("guardrail_violation", f"{who} switched the branch to {now}; {back}")

    def last_good_commit(self) -> str:
        done = [t["commit"] for t in self.progress.tasks if t["status"] == "done" and t.get("commit")]
        good = done[-1] if done else (self.progress.tests_commit or self.progress.base_commit)
        last = [self.progress.final_repair] if self.progress.final_repair.get("commit") else []
        for r in self.progress.test_repairs + last:  # a repair is good too, when it came after the last finished task
            if self.git.is_ancestor(good, r["commit"]):
                good = r["commit"]
        return good

    def tests_at(self) -> Optional[str]:
        """The commit with the locked tests as they count now."""
        return self.progress.test_repairs[-1]["commit"] if self.progress.test_repairs else self.progress.tests_commit

    def reset_tree(self, why: str) -> None:
        if self.progress and self.progress.branch and self.git.branch_exists(self.progress.branch) \
                and self.git.current_branch() != self.progress.branch:
            # never hard-reset whatever branch an agent switched to (it may be main): switch back and halt instead
            self.guard_branch(f"an agent (before a tree reset for: {why})")
        sha = self.last_good_commit()
        discarded = self.git.reset_hard(sha, preserve=self.managed())
        if discarded:
            self.log(f"reset tree to {sha[:8]} ({why}); discarded: {', '.join(discarded)}")
            self.progress.warnings.append(f"tree reset ({why}) discarded {len(discarded)} file(s): {', '.join(discarded)}")

    def code_dirty(self) -> bool:
        """Uncommitted changes outside semipilot's own state files (those are uncommitted for most of a run)."""
        return any(not self.is_managed(f) for f in self.git.status_paths())

    def enforce_protect(self, base: str, who: str) -> None:
        """The change scan (guard.py): stop the run, before anything is committed, when an agent changed a protected
        file or added text matching `protect.diff_patterns`. The attempt is discarded; the message says why and what
        to do. Not a retry: an agent reaching for credentials is something a person has to see."""
        changed = [f for f in self.git.changed_files(base) if not self.is_managed(f)]
        if not changed:
            return
        findings = guard.scan_change(self.rules, changed, self.git.added_lines(base, exclude=self.managed()))
        if not findings:
            return
        self.progress.protect = findings
        self.reset_tree(f"{who} made a protected change")
        raise HaltRun("protected_change", f"{who}: {guard.describe(findings)} Nothing was committed; the attempt was "
                                          f"discarded. Then `semipilot go {self.feature}`.")

    def elapsed_min(self) -> float:
        waited = self.runner.quota_wait_s if self.runner else 0.0  # waiting for a usage limit is not working time
        return max(0.0, time.monotonic() - self.t_start - waited) / 60 + float(self.progress.budget.get("elapsed_min_before_resume", 0))

    def save(self) -> None:
        self.progress.budget["elapsed_min"] = round(self.elapsed_min(), 1)
        if self.runner:
            self.progress.infra = self.runner.outage.summary()
            self.progress.infra["harness"] = self.runner.harness.name
            if self.runner.cost_usd:
                before = float(self.progress.budget.get("cost_usd_before_resume", 0))
                self.progress.budget["cost_usd"] = round(before + self.runner.cost_usd, 4)
                by_role = dict(self.progress.budget.get("cost_by_role_before_resume") or {})
                for role, usd in self.runner.cost_by_role.items():
                    by_role[role] = round(by_role.get(role, 0) + usd, 4)
                self.progress.budget["cost_by_role"] = by_role
            self.progress.budget["usage"] = self.usage_summary()
            if self.runner.denials or self._denials_base:
                self.progress.denials = merge_denials(self._denials_base, self.runner.denials)
        self.progress.test_lock = self.lock.to_json()
        self.progress.save(self.progress_path)
        self.lay.last_run.write_text(self.feature + "\n", encoding="utf-8")

    def usage_summary(self) -> dict:
        """Calls, time and reported usage per role for the whole run (earlier sessions of it included)."""
        now = self.runner.ledger.summary() if self.runner else {}
        return usage_mod.merge(self.progress.budget.get("usage_before_resume"), now)

    def premium_price(self) -> Optional[float]:
        price = (self.cfg.get("cost") or {}).get("premium_request_usd")
        return float(price) if isinstance(price, (int, float)) and price > 0 else None

    def spec_text(self) -> str:
        return self.change.requirements_text(self.tag_regex()) if self.change else ""

    def tag_regex(self) -> str:
        return self.cfg["preflight"]["criterion_tag_regex"]

    def change_items(self) -> Optional[list]:
        """tasks.md items of an OpenSpec change (None when coverage is not required)."""
        if not self.change or not (self.cfg.get("openspec") or {}).get("require_tasks_coverage", True):
            return None
        return self.change.task_items()

    def covers_of(self, task_id: str) -> list[str]:
        t = next((t for t in (self.plan or {}).get("tasks", []) if t["id"] == task_id), None)
        return list((t or {}).get("covers") or [])

    def sync_ticks(self) -> bool:
        """Make tasks.md show exactly what is verified: the items ticked before the run plus the `covers` of every
        done task. Returns True when tasks.md changed."""
        if not self.change or not self.progress:
            return False
        done = set((self.progress.openspec or {}).get("initial_done") or [])
        for e in self.progress.tasks:
            if e["status"] == "done":
                done |= set(self.covers_of(e["id"]))
        return self.change.set_done(done)

    def criteria(self) -> list[dict]:
        c, _ = parse_acceptance_criteria(self.spec_text(), self.cfg["preflight"]["criterion_tag_regex"])
        return c

    def decisions_text(self) -> str:
        return self.decisions_path.read_text(encoding="utf-8") if self.decisions_path.exists() else "(none yet)"

    def questions_text(self) -> str:
        return self.questions_path.read_text(encoding="utf-8") if self.questions_path.exists() else "(no questions were asked)"

    def branch_name(self) -> str:
        """The run branch, from `git.branch` in the config: {type}/{feature} by default (conventional-branch
        style; {type} comes from the spec's frontmatter, feat when absent). In a stage: the stage's branch."""
        if self.stage:
            return self.stage["branch"]
        g = self.cfg["git"]
        template = g.get("branch") or f"{g.get('branch_prefix', 'semipilot/')}{{feature}}-{{date}}"  # pre-0.2 configs
        fm = parse_frontmatter(self.spec_text())
        kind = re.sub(r"[^a-z0-9-]", "", str(fm.get("type") or "feat").lower()) or "feat"
        return template.format(type=kind, feature=self.feature, date=self.now().strftime("%Y%m%d"))

    def commit_message(self, subject: str, kind: Optional[str] = None) -> str:
        """A commit message from `git.commit`: {type}({feature}): {subject}. `kind` overrides the type for the
        loop's own commits (test, docs, chore); tasks use the spec's type (feat by default)."""
        g = self.cfg["git"]
        template = g.get("commit") or f"{g.get('commit_prefix', '[semipilot]')} {{subject}}"  # pre-0.2 configs
        if kind is None:
            fm = parse_frontmatter(self.spec_text())
            kind = re.sub(r"[^a-z0-9-]", "", str(fm.get("type") or "feat").lower()) or "feat"
        subject = subject[:1].lower() + subject[1:] if subject else subject
        return template.format(type=kind, feature=self.feature, subject=subject)

    def run_branches(self) -> dict[str, str]:
        """Branches created by earlier runs in this project: branch → feature (from each feature's progress file)."""
        out = {}
        for slug in self.lay.list_features():
            pp = self.lay.progress(slug)
            if pp.exists():
                try:
                    b = json.loads(pp.read_text(encoding="utf-8")).get("branch")
                except (OSError, ValueError):
                    continue
                if b:
                    out[b] = slug
        return out

    def find_checkpoint(self) -> Optional[tuple[str, dict]]:
        """(branch, progress) of this feature's latest run, wherever its checkpoint is: in the working tree, or
        committed on the run branch (where `finish` commits it — so it is not visible from the base branch)."""
        if self.progress_path.exists():
            try:
                data = json.loads(self.progress_path.read_text(encoding="utf-8"))
                if data.get("branch") and not str(data.get("run_id", "")).startswith("preflight-"):
                    return data["branch"], data
            except (OSError, ValueError):
                pass
        rel = self.lay.rel(self.progress_path)
        found = []
        for b in self.git.local_branches():
            text = self.git.show_file(b, rel)
            if not text:
                continue
            try:
                data = json.loads(text)
            except ValueError:
                continue
            if data.get("feature") == self.feature and data.get("branch") == b:
                found.append((data.get("started_at", ""), b, data))
        if not found:
            return None
        _, b, data = max(found, key=lambda x: x[0])
        return b, data

    def interrupted_run_message(self, branch: str, data: dict) -> str:
        stopped = data.get("stop_reason") or "interrupted before it could record a stop reason"
        base = self.git.current_branch()
        if stopped == "completed":
            return (f"'{self.feature}' was already built on branch {branch} (completed).\n"
                    f"  Review it:     semipilot review {self.feature}\n"
                    f"  Build again:   git branch -D {branch}, then semipilot go {self.feature}")
        return (f"'{self.feature}' already has a run on branch {branch} (stopped: {stopped}).\n"
                f"  Continue it:  semipilot go {self.feature}\n"
                f"  Start over:   git branch -D {branch}   (from {base if base != branch else 'your base branch'}), "
                f"then semipilot go {self.feature}")

    def ensure_gitignore(self) -> None:
        gi = self.lay.root / ".gitignore"
        self.lay.root.mkdir(parents=True, exist_ok=True)
        if not gi.exists() or "runs/" not in gi.read_text(encoding="utf-8"):
            with open(gi, "a", encoding="utf-8") as f:
                f.write("runs/\nlast-run\n")

    # ------------------------------------------------------------------ preflight
    def check_spec(self) -> list[dict]:
        if self.change:
            return self.check_change()
        raise PreflightError(f"no OpenSpec change '{self.feature}' ({self.spec_rel}). Say what you want with "
                             '`semipilot "what I want"`; `semipilot status` lists the changes.')

    def check_change(self) -> list[dict]:
        """Preflight for an OpenSpec change: the semipilot schema, `openspec validate`, a check tag on every scenario,
        a valid approval whose hash still matches the files, and a risk tier."""
        c, rel = self.change, self.change.rel()
        osc = self.cfg.get("openspec") or {}
        if c.archived:
            raise PreflightError(f"'{self.feature}' is archived ({rel}); an archived change is not built again — "
                                 "propose a new change")
        if not c.uses_semipilot():
            raise PreflightError(
                f"{rel} uses the OpenSpec schema '{c.schema() or 'spec-driven'}', not 'semipilot': it is a plain "
                f"OpenSpec change, so build it with /openspec-apply-change. To build it with semipilot, set "
                f"`schema: semipilot` in {rel}/.openspec.yaml, tag every scenario with [check: <test>] and approve it "
                f"with `semipilot spec approve {self.feature}`.")
        if not (c.dir / "proposal.md").exists():
            raise PreflightError(f"{rel}/proposal.md not found — the change has no proposal yet")
        if osc.get("validate", True):
            if not openspec_mod.cli_available(self.cfg):
                raise PreflightError(f"the OpenSpec CLI (`{openspec_mod.cli(self.cfg)[0]}`) is not installed: "
                                     "`npm i -g @fission-ai/openspec` (or the standalone binary, `openspec.command`), "
                                     "or set `openspec.validate: false` in .semipilot/config.yaml on a machine where "
                                     "it cannot be installed")
            ok, out = openspec_mod.validate(self.cfg, self.repo, self.feature)
            if not ok:
                raise PreflightError(f"`openspec validate {self.feature}` failed — fix the change with OpenSpec first:\n"
                                     f"{out[-1500:]}")
            self.log(f"openspec validate {self.feature}: valid")
        scen = c.scenarios(self.tag_regex())
        if not scen:
            raise PreflightError(f"{rel} has no scenario under ADDED or MODIFIED requirements: nothing the loop could "
                                 "prove. A change without behaviour to verify (`skip_specs: true`, a refactor) is "
                                 "built with /openspec-apply-change or as a chore.")
        untagged = [s for s in scen if not s.ref]
        if untagged:
            raise PreflightError("scenarios without a machine-checkable [check: ...] tag on their heading:\n  - "
                                 + "\n  - ".join(s.label for s in untagged)
                                 + "\nEvery scenario names the test that proves it, e.g. "
                                   "`#### Scenario: Filtered export [check: export_csv_respects_filters]`.")
        refs = [s.ref for s in scen]
        dup = sorted({r for r in refs if refs.count(r) > 1})
        if dup:
            raise PreflightError(f"check ref(s) used by more than one scenario: {', '.join(dup)} — give each scenario "
                                 "its own test, so the evidence names one scenario per test")
        problems = [] if self.stage.get("planning") else c.approval_problems()  # the plan is part of what you approve
        if problems:
            raise PreflightError(f"{rel}: {problems[0]}. Build it with `semipilot {self.feature}`: a "
                                 "critic reads it and you approve it there. (By hand: `semipilot spec critique "
                                 f"{self.feature}`, then `semipilot spec approve {self.feature}`.)")
        declared, _ = c.risk()
        try:
            risk_mod.declared_risk({"risk": declared or ""})
            risk_mod.default_risk(self.cfg)
        except risk_mod.RiskError as e:
            raise PreflightError(f"{rel}/proposal.md, ## Risk: {e}")
        if declared is None and (self.cfg.get("autonomy") or {}).get("require_risk"):
            raise PreflightError(f"{rel}/proposal.md has no `## Risk` section (low | medium | high, then one sentence on "
                                 "what the tests would not catch); `autonomy.require_risk` is on.")
        return self.criteria()

    def check_approval_still_holds(self, branch: str) -> None:
        """An OpenSpec change edited during a run (on the run branch) needs a new approval before the run goes on."""
        if not self.change:
            return
        c, rel = self.change, self.change.rel()
        if self.git.current_branch() == branch:
            problems, where = c.approval_problems(), ""
        else:  # judge the change as it is on the run branch, not on the branch that happens to be checked out
            import tempfile
            tmp = Path(tempfile.mkdtemp(prefix="semipilot-change-"))
            try:
                found = False
                for f in c.hashed_files() + [c.approval_path, c.dir / ".openspec.yaml"]:
                    txt = self.git.show_file(branch, self.lay.rel(f))
                    if txt is None:
                        continue
                    found = True
                    dest = tmp / f.relative_to(c.dir)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_text(txt, encoding="utf-8")
                if not found:
                    return
                problems = openspec_mod.Change(self.repo, c.id, tmp).approval_problems()
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            where = f" on {branch}"
        if problems:
            raise PreflightError(f"{rel}{where}: {problems[0]}. Approve it again on the run branch "
                                 f"(`semipilot spec approve {self.feature}`), then `semipilot go {self.feature}`.")

    def check_knowledge_layer(self) -> None:
        if not self.kl:
            return
        cmd = self.kb_validate_cmd
        r = subprocess.run(cmd, shell=True, cwd=self.repo, capture_output=True, text=True)
        if r.returncode != 0:
            raise PreflightError(f"knowledge layer unhealthy (`{cmd}` failed) — fix the cards before a run:\n{(r.stdout + r.stderr)[-1500:]}")
        self.log("knowledge layer healthy")
        known, new = self.split_tags()
        vocab = self.repo / "docs" / "cards" / "_vocabulary.md"
        listed = set(re.findall(r"^- `([a-z0-9-]+)`", vocab.read_text(encoding="utf-8"), re.MULTILINE)) if vocab.exists() else set()
        unknown = [t for t in new if t not in listed]
        if unknown:
            raise PreflightError(f"unknown tag(s) {', '.join(unknown)}: not in docs/cards/_vocabulary.md. Fix the spec domains of "
                                 f"{self.spec_rel} or its `Tags:` line, or add the tag to the vocabulary")
        if known:
            self.resolved_knowledge()  # unknown tags fail here, before anything is spent
            self.log(f"knowledge resolved for tags {', '.join(known)}")
        if new:
            self.log(f"no card yet for {', '.join(new)}: written with the code")

    def resolved_knowledge(self) -> str:
        """The reading list for the requirements' tags, resolved once per run by the orchestrator (deterministic, and
        no agent needs shell access to retrieve knowledge)."""
        if self._resolved is None:
            cmd = self.kb_resolve_cmd.replace("{tags}", shlex.quote(",".join(self.split_tags()[0])))
            r = subprocess.run(cmd, shell=True, cwd=self.repo, capture_output=True, text=True)
            if r.returncode != 0:
                where = (f"the spec domains of {self.spec_rel} (name them after vocabulary tags) or a `Tags:` line in "
                         "its proposal.md")
                raise PreflightError(f"knowledge layer: `{cmd}` failed — fix {where}, or the cards:\n"
                                     f"{(r.stdout + r.stderr)[-1500:]}")
            self._resolved = r.stdout.strip()
        return self._resolved

    def tags(self) -> list[str]:
        """The change's tags (its spec domains, or `Tags:` in the proposal): the retrieval key for the knowledge layer."""
        m = re.search(r"^\s*[-*]?\s*\**Tags\**\s*:\s*(.+)$", self.spec_text(), re.MULTILINE | re.IGNORECASE)
        if not m:
            return []
        tags = [t.strip().strip("`*_") for t in re.split(r"[,\s]+", m.group(1))]
        tags = [t for t in tags if t]
        bad = [t for t in tags if not re.fullmatch(r"[a-z0-9-]+", t)]
        if bad:  # tags reach a shell command line: only the vocabulary's own alphabet is accepted
            raise PreflightError(f"invalid knowledge tag(s) {', '.join(repr(b) for b in bad)} "
                                 + f"from the spec domains / Tags: line of {self.spec_rel}: tags are lowercase letters, digits and hyphens")
        return tags

    def kl_context(self) -> dict:
        """Prompt variables describing where module knowledge comes from. With a knowledge layer the orchestrator
        has already resolved the requirements' tags; the agent gets the exact reading list, not a command to run."""
        _, listed = self.instructions()
        protected = f"Never modify {listed}, `AGENTS.md`, `CLAUDE.md` or `.github/instructions/`."
        rule = ""
        if self.change:
            rel = self.change.rel()
            protected += (f" The requirements are the OpenSpec change `{rel}/`: `proposal.md` (why, impact, risk), "
                          "`specs/**/spec.md` (behaviour: requirements and scenarios; each scenario's `[check: <ref>]` "
                          "names the test that proves it), `design.md` (how) and `tasks.md` (the human checklist). "
                          "Never create, change or delete anything under `openspec/` — the orchestrator ticks "
                          "`tasks.md` itself when a task is verified.")
            items = self.change.task_items()
            if items and (self.cfg.get("openspec") or {}).get("require_tasks_coverage", True):
                listing = "\n".join(f"  - `{it.id}`{' (already done)' if it.done else ''}: {it.text}" for it in items)
                rule = ("- `tasks.md` is the plan the person read and approved; yours adds what the agents need to build it "
                        "(files, interfaces, checks), not a second plan. Plan **one task per open item, in the order of "
                        "`tasks.md`**, and list it in `covers` (add `\"covers\": [\"1.1\"]` to each task object). Split an "
                        "item into two tasks only when the sizing rules force it, and join two only when both are tiny and "
                        "change the same files. Plan no work that `tasks.md` does not have; if something essential is "
                        "missing from it, answer `BLOCKED: <what is missing>`. An id that is not below is rejected. The "
                        "items:\n" + listing)
        if self.git.local and self.git.local.user:
            protected += (" These paths are the user's local files and must not be created, changed or deleted: "
                          + ", ".join(f"`{p}`" for p in self.git.local.user)
                          + ". If the feature cannot be built without changing one of them, answer `BLOCKED: <which file and why>`.")
        if self.kl:
            known, new = self.split_tags()
            where = ("This repository has a knowledge layer: one card per module in `docs/cards/`. Module knowledge comes "
                     "from it, not from searching the codebase. ")
            if known:
                where += (f"The orchestrator resolved the requirements' tags ({', '.join(known)}); read ONLY the "
                          "cards (L1) below and the deep docs (L2) a card points you to, and open code only inside the "
                          "listed code paths (L3):\n\n```\n" + self.resolved_knowledge() + "\n```\n\n")
            if new:
                where += (f"No card owns {', '.join(f'`{t}`' for t in new)} yet: this change builds that module, and its "
                          "card is written with the code. ")
            return {"knowledge": where + "Honor every card's `invariants:` and `public_contracts:`. " + protected,
                    "openspec_rule": rule, "card_rule": self.card_rule(new),
                    "knowledge_updates_rule": (
                        "Also output `knowledge_updates`: one line per card the change creates or makes stale "
                        "(`docs/cards/<card>.md: <delta>`). The implementer updates the cards in the task that changes the "
                        "module; do not list cards in `expected_files`.")}
        return {"knowledge": (
            f"Follow the repository's instructions: {listed}, and any `.github/instructions/*.instructions.md` whose "
            "`applyTo` matches the files involved. " + protected),
            "openspec_rule": rule, "card_rule": "- Never create files under `docs/cards/`.",
            "knowledge_updates_rule": "`knowledge_updates` may be omitted (no knowledge layer in this repository)."}

    # ------------------------------------------------------------------ the knowledge layer inside the loop
    def split_tags(self) -> tuple[list[str], list[str]]:
        """The change's tags: (owned by a card, not owned yet — a module this change builds)."""
        owned = set()
        for f in sorted((self.repo / "docs" / "cards").glob("*.md")):
            if f.name.startswith("_"):
                continue
            m = re.search(r"^owns:\s*(.*?)(?=^\w+:|^---)", f.read_text(encoding="utf-8"), re.MULTILINE | re.DOTALL)
            owned |= set(re.findall(r"[a-z0-9][a-z0-9-]*", m.group(1))) if m else set()
        tags = self.tags()
        return [t for t in tags if t in owned], [t for t in tags if t not in owned]

    def card_rule(self, new: list[str]) -> str:
        """What the implementer does with cards. The text is its work; the scripts check it (`check_cards`)."""
        system = re.sub(r"[^a-z0-9]+", "-", self.repo.name.lower()).strip("-") or "app"
        L = ["- Knowledge cards: when this task changes what a card in `docs/cards/` says (its `code:` paths, "
             "`depends_on:`, `public_contracts:`, `invariants:` or its summary), update that card in this task: the "
             "stale lines only, at most 80 lines per card. A change the card does not mention needs no card edit.",
             "- Never edit `docs/cards/_vocabulary.md` or `docs/cards/manifest.json`."]
        if new:
            L.append(f"- No card owns the tag(s) {', '.join(new)} yet. The task that creates the module also writes its card "
                     f"`docs/cards/<tag>.md`: frontmatter `id: {system}.<tag>`, `owns: [<tag>]`, `depends_on: [<ids of cards it "
                     "imports from>]`, `public_contracts:`, `code:` (existing paths, folders end in /), `docs: []`, "
                     "`invariants:`, then 3-8 sentences. `docs/cards/_templates/card.template.md` is the template.")
        return "\n".join(L)

    def is_card(self, path: str) -> bool:
        return self.kl and path.startswith("docs/cards/") and not path.startswith(("docs/cards/_vocabulary", "docs/cards/_templates/"))

    def check_cards(self, last: bool) -> Optional[str]:
        """The scripts' part of the knowledge layer, after every attempt: validate the cards, require a card for every
        tag of the change by its last task, regenerate the manifest. Returns what is wrong, or None. No agent call."""
        if not self.kl:
            return None
        r = subprocess.run(self.kb_validate_cmd, shell=True, cwd=self.repo, capture_output=True, text=True)
        if r.returncode != 0:
            return f"### knowledge cards\n`{self.kb_validate_cmd}` failed. Fix the cards you wrote:\n{(r.stdout + r.stderr)[-2000:]}"
        missing = self.split_tags()[1] if last else []
        if missing:
            return (f"### knowledge cards\nNo card owns {', '.join(missing)}. This is the change's last task: write "
                    f"docs/cards/<tag>.md for the module it built.\n{self.card_rule(missing)}")
        if self.kb_validate_cmd.rstrip().endswith("validate"):
            index = self.kb_validate_cmd.rstrip()[: -len("validate")] + "index"
            subprocess.run(index, shell=True, cwd=self.repo, capture_output=True, text=True)
        return None


    def render_implementation_plan(self) -> None:
        """implementation-plan.md: the planner's plan for people. A plan that came from tasks.md is tasks.md."""
        if not self.plan or self.progress.openspec.get("plan_from") == "tasks.md":
            self.lay.implementation_plan(self.feature).unlink(missing_ok=True)
            return
        L = [f"# Implementation Plan — {self.feature}", "",
             f"Generated by PilotInLoop run `{self.progress.run_id}` from `{self.spec_rel}`. Source of truth for the run: `plan.json`.", ""]
        items = {it.id: it.text for it in self.change.task_items()} if self.change else {}
        if items:
            L += [f"The plan to read is `{self.spec_rel}/tasks.md`. This file adds, item by item, what the agents build it with: "
                  "the files each task may change, the interfaces it creates and the checks that prove it.", ""]
        r = self.progress.risk or {}
        if r.get("effective"):
            why = f" (raised because the plan touches {', '.join(r['escalated_by'][:4])})" if r.get("escalated_by") else ""
            gates = r.get("gates") or {}
            asks = ("this plan waits for your approval before anything is built: `semipilot go "
                    f"{self.feature}`, or `semipilot replan {self.feature} -m \"<what to change>\"`"
                    + (" — and the run stops after every task for you to read its commit" if gates.get("task_review") else "")
                    ) if gates.get("plan_approval") else "the run does not stop for a human; the review is at the end"
            L += [f"**Risk tier: {r['effective']}**{why} — {asks}.", "",
                  "What to look at here: the decisions that will be hard to change later — interfaces, where things "
                  "live, what depends on what, the order of the tasks.", ""]
        L += ["## Tasks", ""]
        for t in topo_sort(self.plan["tasks"]):
            covered = [items[c] if items[c].startswith(c) else f"{c} {items[c]}" for c in t.get("covers") or [] if c in items]
            L += [f"### {t['id']} — {t['title']} ({t['size']})", ""] + [f"> tasks.md {c}" for c in covered] + ([""] if covered else []) + [
                  t["description"], "",
                  f"- Depends on: {', '.join(t['depends_on']) or 'none'}",
                  f"- Files to change: {', '.join('`' + f + '`' for f in t['expected_files'])}",
                  f"- Test plan (acceptance refs): {', '.join(t['acceptance_checks'])}"]
            if t.get("covers"):
                L += [f"- Covers tasks.md: {', '.join(t['covers'])}"]
            if t.get("interfaces"):
                L += ["- Interfaces:"] + [f"  - `{i}`" for i in t["interfaces"]]
            L += [""]
        L += ["## Knowledge updates", "", "Cards this change creates or updates, in the task that changes the module:", ""]
        L += [f"- {k}" for k in self.plan.get("knowledge_updates") or []] or ["- (planner listed none" + ")"]
        L += [""]
        self.lay.implementation_plan(self.feature).write_text("\n".join(L), encoding="utf-8")

    def check_config(self) -> None:
        try:
            get_harness(self.cfg)
        except UnknownHarnessError as e:
            raise PreflightError(f"{e} (set `harness:` in .semipilot/config.yaml)")
        if not self.cfg.get("checks"):
            raise PreflightError("no `checks` configured in .semipilot/config.yaml (run `semipilot init`, then edit)")
        for chk in self.cfg["checks"]:
            if str(chk.get("cmd", "")).lstrip().startswith("#"):
                raise PreflightError(f"check `{chk.get('name')}` is still a TODO in .semipilot/config.yaml")
        bad = guard.validate(self.rules)
        if bad:
            raise PreflightError("; ".join(bad))

    def commit_feature_files(self, what: str) -> None:
        """If the only uncommitted files are this feature's own Markdown (spec, answers), commit them —
        that is the human's gate work, and asking them to git-add it is a papercut."""
        if self.private:  # semipilot's files are local: nothing to commit
            return
        feat_rel = self.lay.rel(self.lay.spec_root(self.feature)) + "/"
        dirty = self.git.status_paths()
        if dirty and all(f.startswith(feat_rel) or f.startswith(self.lay.rel(self.lay.root) + "/.gitignore") for f in dirty):
            self.git.run("add", "-A", "--", feat_rel, self.lay.rel(self.lay.root / ".gitignore"))
            self.git.run("commit", "-q", "--no-verify", "-m", self.commit_message(what, kind="docs"))
            self.log(f"committed {feat_rel} ({what})")

    def check_no_earlier_run(self) -> None:
        """A second `run` of a feature whose run branch exists is almost always a retry after an interruption:
        say `resume`, before any other check can send the user somewhere else."""
        cp = self.find_checkpoint()
        if cp and self.git.branch_exists(cp[0]):
            raise PreflightError(self.interrupted_run_message(*cp))

    def check_tree(self, stack: bool = False) -> None:
        self.commit_feature_files("spec and answers")
        if self.git.is_dirty():
            raise PreflightError("working tree is dirty; commit or stash before a run")
        if self.stage:
            if self.git.current_branch() != self.stage["branch"]:
                raise PreflightError(f"the stage builds on {self.stage['branch']}, but {self.git.current_branch()} is checked out")
            return
        if self.git.branch_exists(self.branch_name()):
            raise PreflightError(f"branch {self.branch_name()} already exists; delete it, or pass --branch <name> "
                                 f"(the pattern is `git.branch` in .semipilot/config.yaml)")
        base = self.git.current_branch()
        earlier = self.run_branches()
        if base in earlier and not stack:
            raise PreflightError(f"you are on {base}, the branch of an earlier semipilot run ({earlier[base]}). The run "
                                 f"branches off the branch you are on, so this would stack the feature on top of that "
                                 f"unreviewed work. Check out your base branch first (e.g. `git checkout main`), or pass "
                                 f"--stack if stacking is what you want.")
        if base == "HEAD":
            raise PreflightError("detached HEAD; check out the branch the feature should be built on")
        self.log(f"base: {base} @ {self.git.head()[:10]} → the run will create {self.branch_name()} from here")

    def check_agent(self) -> None:
        """Free checks only: the agent CLI is installed (and the optional auth/expiry checks). No model call — the
        planner's questions call right after is the first real call, and a login problem there halts cleanly before
        any branch exists (with --no-questions, `resume` after logging in continues at planning)."""
        h = self.runner.harness
        if shutil.which(h.executable[0]) is None:
            raise PreflightError(f"{h.label} not found ({h.executable[0]}): {h.install_hint}")
        pf = self.cfg["preflight"]
        if pf.get("auth_check_cmd"):
            r = subprocess.run(pf["auth_check_cmd"], shell=True, cwd=self.repo, capture_output=True, text=True)
            if r.returncode != 0:
                raise PreflightError(f"auth check `{pf['auth_check_cmd']}` failed:\n{(r.stdout + r.stderr)[-1500:]}")
        exp_env = next((e for e in (pf.get("token_expiry_env"), "COPILOT_TOKEN_EXPIRES_AT") if e and os.environ.get(e)), None)
        if exp_env:
            expires = dt.datetime.fromisoformat(os.environ[exp_env])
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=dt.timezone.utc)
            need = dt.timedelta(seconds=self.cfg["budget"]["wall_clock_seconds"])
            if expires < self.now() + need:
                raise PreflightError(f"token expires at {expires.isoformat()} — before the {need} wall-clock budget ends")

    def ask_questions(self, crit: list[dict]) -> int:
        """Questions-only planner pass. Writes questions.md; returns the number of questions."""
        prompt = self.prompt("planner-questions", feature=self.feature, spec_path=self.spec_rel, criteria=crit, **self.kl_context())
        res = self.runner.run("planner", prompt, "planner-questions")
        text = res.text.strip() + "\n"
        self.questions_path.parent.mkdir(parents=True, exist_ok=True)
        self.questions_path.write_text(text, encoding="utf-8")
        n, _ = parse_questions(text)
        return n

    # ------------------------------------------------------------------ run
    def run(self, skip_questions: bool = False, preflight_only: bool = False, stack: bool = False) -> str:
        """Full run. Raises NeedsAnswers when the human has questions to answer first.
        `preflight_only` stops after the checks and the questions (step 3 of the flow).
        The run branch is created from the branch that is checked out; `stack` allows that to be another
        semipilot branch."""
        self.ensure_gitignore()
        self.check_config()
        if not self.stage:
            self.check_no_earlier_run()
        crit = self.check_spec()
        self.check_knowledge_layer()
        self.check_tree(stack=stack)
        self.make_ready()
        self.log(f"{self.feature}: OpenSpec change, {len(crit)} tagged scenario(s), approval valid, tree clean")

        # temporary progress for the preflight logs
        pre_id = f"preflight-{self.feature}-{self.now().strftime('%Y%m%d-%H%M%S')}"
        self.progress = Progress(run_id=pre_id, feature=self.feature, branch=self.branch_name(),
                                 started_at=self.now().isoformat(), base_commit=self.git.head())
        self.make_runner()
        self.check_agent()
        self.log(f"{self.runner.harness.label} installed ({self.runner.harness.executable[0]})")

        if not skip_questions:
            if self.questions_path.exists():
                n, answered = parse_questions(self.questions_path.read_text(encoding="utf-8"))
                if n and answered < n:
                    raise NeedsAnswers(self.questions_path, n - answered)
                self.log(f"questions: {answered}/{n} answered")
            else:
                n = self.ask_questions(crit)
                if n:
                    # keep the questions file so the human can answer; the tree is otherwise untouched
                    raise NeedsAnswers(self.questions_path, n)
                self.log("planner has no open questions")
        self.commit_feature_files("questions")
        if preflight_only:
            self.log("preflight OK — ready to run")
            return "preflight_ok"
        if self.git.is_dirty():
            raise PreflightError("working tree is dirty; commit or stash before a run")

        # the real run
        self.begin_run()
        try:
            self.stage_plan(crit)
            self.gate_plan()
            self.stage_tests(crit)
            self.stage_implement()
            self.progress.stop_reason = self.progress.stop_reason or self.end_reason()
            self.stage_review()
        except HaltRun as h:
            self.on_halt(h)
        finally:
            self.finish()
        return self.progress.stop_reason

    def make_ready(self) -> None:
        """`ready:` and `environment:` for a change built outside a stage (a stage asks the person, and sets its own hook).
        Without this its checks miss what the config names, and that looks like broken code."""
        if self.cfg.get("_ready") or not ready_mod.configured(self.cfg):
            return
        missing = ready_mod.problems(self.cfg, self.repo, say=self.log)
        if missing:
            raise PreflightError(f"not yet: {missing[0]['name']}. {missing[0]['fix']}")
        self.cfg["_ready"] = self.settle

    def settle(self) -> bool:
        """A check failed: was something not running? True when it is there again, so the check is worth another go."""
        names = list((self.cfg.get("environment") or {}).get("names") or {})
        before, started = [os.environ.get(n) for n in names], []
        missing = ready_mod.problems(self.cfg, self.repo, say=lambda m: (started.append(m), self.log(m)))
        if missing:
            raise HaltRun("not_ready", f"not yet: {missing[0]['name']}. {missing[0]['fix']}")
        return bool(started) or before != [os.environ.get(n) for n in names]

    def begin_run(self) -> None:
        """The run's branch (a new one; in a stage the stage's), checkpoint, decisions file and runner."""
        base_branch = self.stage.get("base") or self.git.current_branch()
        branch = self.branch_name()
        if not self.stage:
            self.git.create_branch(branch)
        run_id = f"{self.feature}-{self.now().strftime('%Y%m%d-%H%M%S')}"
        self.progress = Progress(run_id=run_id, feature=self.feature, branch=branch,
                                 started_at=self.now().isoformat(), base_commit=self.git.head(),
                                 base_branch=base_branch)
        if self.change:
            self.progress.openspec = {"change": self.change.rel(), "hash": self.change.content_hash(),
                                      "initial_done": [it.id for it in self.change.task_items() if it.done]}
        self.decisions_path.parent.mkdir(parents=True, exist_ok=True)
        self.decisions_path.write_text(f"# Decisions — {self.feature} ({run_id})\n\n"
                                       "Assumptions the loop made where the spec was silent. Read before the diff.\n\n",
                                       encoding="utf-8")
        self.make_runner()
        self.save()
        self.log(f"run {run_id} on branch {branch} (from {base_branch})")

    def plan_only(self, feedback: str = "") -> str:
        """Plan a stage's risky change before its approval, so the plan is part of what the person says yes to.
        Returns `plan_approval` (the plan is there) or the stop reason that prevented it."""
        self.ensure_gitignore()
        self.check_config()
        crit = self.check_spec()
        self.check_knowledge_layer()
        self.check_tree()
        self.begin_run()
        self.check_agent()
        self.progress.plan_feedback = feedback.strip()
        try:
            self.stage_plan(crit)
            self.progress.stop_reason = "plan_approval"
            self.progress.stop_detail = "part of the stage's approval"
        except HaltRun as h:
            self.on_halt(h)
        finally:
            self.finish()
        return self.progress.stop_reason

    def accept_plan(self) -> None:
        """The stage was approved: so is this plan. The build starts from the commit that recorded the approval."""
        self._load_for_gate(("plan_approval",))
        if not self.plan:
            raise PreflightError("the plan is missing (plan.json)")
        self.progress.plan_approval = {"at": self.now().isoformat(), "plan_sha": self.plan_sha()}
        if self.change:
            self.progress.openspec["hash"] = self.change.content_hash()
        self.progress.base_commit = self.git.head()
        self.progress.save(self.progress_path)
        self.commit_state("plan approved")

    def end_reason(self) -> str:
        """`completed` only when every task is done; tasks left blocked make it `completed_with_blocked`."""
        return "completed" if all(t["status"] == "done" for t in self.progress.tasks) else "completed_with_blocked"

    def on_halt(self, h: HaltRun) -> None:
        self.progress.stop_reason, self.progress.stop_detail = h.reason, h.detail
        for t in self.progress.tasks:
            if t["status"] == "in_progress":
                t["status"] = "pending"
                if t["attempts"] > 0:
                    t["attempts"] -= 1
                    self.progress.budget["iterations_used"] = max(0, self.progress.budget["iterations_used"] - 1)
        self.log(f"{'waiting for you' if h.reason in HUMAN_GATES else 'HALT'}: {h.reason} — {h.detail}")

    def resume(self) -> str:
        cp = self.find_checkpoint()
        if not cp or not self.git.branch_exists(cp[0]):
            raise PreflightError(f"nothing to resume for '{self.feature}': no run has started yet (no checkpoint on "
                                 f"any local branch). Start one with `semipilot go {self.feature}`.")
        branch = cp[0]
        self.check_approval_still_holds(branch)
        self.make_ready()
        if self.git.current_branch() != branch:
            if self.git.is_dirty():
                raise PreflightError(f"the run is on branch {branch}, but you are on {self.git.current_branch()} with "
                                     "uncommitted changes; commit or stash them, then `semipilot go "
                                     f"{self.feature}` again (it switches to {branch} itself)")
            self.git.checkout(branch)
            self.log(f"switched to the run branch {branch}")
        self.progress = Progress.load(self.progress_path)
        self.progress.budget["elapsed_min_before_resume"] = self.progress.budget.get("elapsed_min", 0)
        self.progress.budget["cost_usd_before_resume"] = self.progress.budget.get("cost_usd", 0)
        self.progress.budget["cost_by_role_before_resume"] = dict(self.progress.budget.get("cost_by_role") or {})
        self.progress.budget["usage_before_resume"] = self.progress.budget.get("usage") or {}
        self._denials_base = dict(self.progress.denials or {})
        self.progress.protect = []
        if self.progress.stop_reason == "task_review":  # resuming after a per-task stop accepts the task just read
            for t in self.progress.tasks:
                if t.get("review") == "pending":
                    t["review"] = "accepted"
        self.t_start = time.monotonic()  # an automatic resume after a retry window must not count the sleep
        self.progress.stop_reason = None
        self.progress.stop_detail = ""
        self.lock.from_json(self.progress.test_lock)
        plan_path = self.sdir() / "plan.json"
        if not plan_path.exists() and self.lay.plan_json(self.feature).exists():
            plan_path.write_text(self.lay.plan_json(self.feature).read_text(encoding="utf-8"), encoding="utf-8")
        self.plan = json.loads(plan_path.read_text(encoding="utf-8")) if plan_path.exists() else None
        if self.plan is None and self.progress.tasks:
            raise PreflightError(f"plan.json missing at {plan_path} and in {self.lay.rel(self.lay.feature_dir(self.feature))}")
        self.make_runner()
        if self.git.is_dirty():
            self.reset_tree("resume with dirty tree")
        for t in self.progress.tasks:
            if t["status"] == "in_progress":
                t["status"] = "pending"
            elif t["status"] == "blocked":
                # resume after answering the question / fixing the cause: the task gets a fresh set of attempts
                t.update({"status": "pending", "attempts": 0, "blocked_reason": None, "contract_fixes": 0,
                          "scope_violations": 0, "escalated": False, "stuck": False})
        try:
            crit = self.criteria()
            if self.plan is None:  # halted while planning (outage, quota, BLOCKED:, a human's replan): plan again
                self.stage_plan(crit)
            self.gate_plan()
            if self.progress.tests_commit is None:  # halted before the tests were locked: write them now
                self.stage_tests(crit)
            self.stage_implement()
            self.progress.stop_reason = self.progress.stop_reason or self.end_reason()
            self.stage_review()
        except HaltRun as h:
            self.on_halt(h)
        finally:
            self.finish()
        return self.progress.stop_reason

    def finish(self) -> None:
        try:
            if self.plan:
                self.lay.plan_json(self.feature).write_text(json.dumps(self.plan, indent=2), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
        self.save()
        self.write_report()
        self.commit_state()
        self.maybe_schedule_retry()

    def commit_state(self, what: Optional[str] = None) -> None:
        if self.private:  # the checkpoint and report stay local files; the run branch holds only the feature's code
            return
        if self.progress.branch and self.git.branch_exists(self.progress.branch) and self.git.current_branch() != self.progress.branch:
            self.log(f"not committing run state: {self.git.current_branch()} is checked out, not {self.progress.branch}")
            return
        self.ensure_gitignore()
        paths = [m for m in self.managed() if (self.repo / m.rstrip("/")).exists() and not m.endswith("runs/")]
        paths.append(self.lay.rel(self.lay.root / ".gitignore"))
        self.git.run("add", "-A", "--", *paths)
        if self.git.run("diff", "--cached", "--name-only").strip():
            self.git.run("commit", "-q", "--no-verify", "-m", self.commit_message(what or f"run state ({self.progress.stop_reason or 'update'})", kind="chore"))

    def maybe_schedule_retry(self) -> None:
        win = self.cfg["infra"].get("retry_window")
        if not win or self.progress.stop_reason not in (AGENT_UNAVAILABLE, LEGACY_AGENT_UNAVAILABLE):
            return
        hh, mm = (int(x) for x in win.split(":"))
        now = self.now().astimezone()
        target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if now < target:
            wait = (target - now).total_seconds()
            self.log(f"breaker tripped before {win}; sleeping {wait / 60:.0f} min then resuming once")
            self.sleep(wait)
            self.resume()

    # ------------------------------------------------------------------ plan + critique
    def stage_plan(self, crit: list[dict]) -> None:
        rejections_text, plan, accepted = "", None, False
        if self.progress.plan_feedback:  # a human read the previous plan and asked for changes (`semipilot replan`)
            rejections_text = ("### The human reviewer of your previous plan (this outranks the critics)\n"
                               + self.progress.plan_feedback.strip())
        plan = self.plan_from_tasks(crit)
        accepted = plan is not None  # tasks.md is the plan: the spec critic and the person read it, no planner and no plan critic
        self.progress.openspec["plan_from"] = "tasks.md" if accepted else "planner"
        rounds = 0 if accepted else self.cfg["budget"]["max_critique_rounds"]
        open_issues: Optional[dict] = None  # critic -> its issues last round; a critic that accepted is not asked again
        for rnd in range(rounds):
            plan = self.call_planner(crit, rejections_text)
            verdicts = self.call_critics(plan, rnd, open_issues)
            open_issues = {v["critic"]: v["issues"] for v in verdicts if v["verdict"] != "accept"}
            if all(v["verdict"] == "accept" for v in verdicts):
                self.log(f"plan accepted by critics (round {rnd + 1}, {len(plan['tasks'])} tasks)")
                accepted = True
                break
            rejections_text = "\n\n".join(f"### {v['critic']}\n" + "\n".join(f"- {i}" for i in v["issues"]) for v in verdicts if v["verdict"] != "accept")
            if self.progress.plan_feedback:
                rejections_text = ("### The human reviewer of an earlier plan (still applies; outranks the critics)\n"
                                   + self.progress.plan_feedback.strip() + "\n\n" + rejections_text)
            self.append_rejection_log(rnd, verdicts)
        if not accepted:
            raise HaltRun("plan_rejected", f"critics rejected the plan {rounds} time(s); see {self.lay.rel(self.rejections_path)}")
        self.plan = plan
        (self.sdir() / "plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
        self.progress.plan_accepted_at = self.now().isoformat()
        self.progress.plan_feedback = ""
        self.progress.plan_approval = {}  # a new plan is a new thing to approve
        self.assess_risk()
        self.render_implementation_plan()
        self.progress.tasks = [
            {"id": t["id"], "title": t["title"], "status": "pending", "attempts": 0, "commit": None,
             "blocked_reason": None, "contract_fixes": 0, "diff": None}
            for t in topo_sort(plan["tasks"])
        ]
        self.save()

    def plan_from_tasks(self, crit: list[dict]) -> Optional[dict]:
        """The plan as `tasks.md` has it (taskplan.py), or None: then the planner makes it."""
        items = self.change.task_items() if self.change else []
        if not (self.cfg.get("openspec") or {}).get("plan_from_tasks", True) or self.progress.plan_feedback or not taskplan.has_facts(items):
            return None
        plan, errors = taskplan.from_items(self.feature, items, self.cfg["tests"]["patterns"])
        errors = errors or validate_plan(plan, self.cfg, crit, self.git.local, items=items, forbidden=[openspec_mod.OPENSPEC_DIR + "/"])
        if errors:
            self.log(f"tasks.md is not a complete plan → the planner: {'; '.join(errors)}")
            return None
        self.log(f"plan from tasks.md ({len(plan['tasks'])} tasks): no planner needed")
        return plan

    def call_planner(self, crit: list[dict], rejections: str) -> dict:
        for attempt in range(1, 3):
            from .categories import prompt_list
            prompt = self.prompt("planner-plan", feature=self.feature, spec_path=self.spec_rel, categories=prompt_list(self.cfg),
                                 questions_path=self.questions_rel, criteria=crit, rejections=rejections or "(none)",
                                 max_files=self.cfg["guardrails"]["max_expected_files_per_task"], **self.kl_context())
            res = self.runner.run("planner", prompt, f"planner-plan-{attempt}")
            q = blocked_question(res.text)
            if q:
                raise HaltRun("blocked", f"the planner needs an answer: {q}")
            plan = Runner.extract_json(res.text)
            errors = (validate_plan(plan, self.cfg, crit, self.git.local, items=self.change_items(),
                                    forbidden=[openspec_mod.OPENSPEC_DIR + "/"])
                      if plan else ["no JSON object found in planner output"])
            if not errors:
                return plan
            self.log(f"plan attempt {attempt} invalid: {errors}")
            rejections = (rejections + "\n\n### Schema/sizing validation errors\n" + "\n".join(f"- {e}" for e in errors)).strip()
        raise HaltRun("plan_rejected", "planner could not produce a valid plan in 2 attempts")

    def call_critics(self, plan: dict, rnd: int, open_issues: Optional[dict] = None) -> list[dict]:
        """`open_issues`: a later round. Only the critics that rejected read again, and they check their own issues."""
        out = []
        files = [f for t in plan["tasks"] for f in t.get("expected_files", [])]
        try:
            tier = risk_mod.assess(parse_frontmatter(self.spec_text()), self.cfg, files)["effective"]
        except risk_mod.RiskError:
            tier = "high"  # assess_risk says what is wrong with it
        for critic in (self.cfg.get("plan_critics") or {}).get(tier) or []:
            if open_issues is not None and critic not in open_issues:
                continue
            prompt = self.prompt(critic, plan_json=plan, spec_path=self.spec_rel, questions_path=self.questions_rel,
                                 max_files=self.cfg["guardrails"]["max_expected_files_per_task"], **self.kl_context())
            if open_issues:
                prompt += ("\n\n## This is a second look\nYou rejected the previous plan for these issues:\n"
                           + "\n".join(f"- {i}" for i in open_issues[critic])
                           + "\nCheck only whether the plan above fixes them without breaking what you checked before. Do not start "
                             "a new review: reject only for one of these issues or for a new problem that the fix itself caused.")
            res = self.runner.run(critic, prompt, f"{critic}-round{rnd + 1}")
            v = Runner.extract_json(res.text) or {"verdict": "reject", "issues": ["critic returned no JSON verdict"]}
            v.setdefault("issues", [])
            v["critic"] = critic
            out.append(v)
        self.progress.critique.append({"round": rnd + 1, "verdicts": out})
        return out

    def append_rejection_log(self, rnd: int, verdicts: list[dict]) -> None:
        self.rejections_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.rejections_path, "a", encoding="utf-8") as f:
            f.write(f"\n## {self.now().date()} — run {self.progress.run_id} — critique round {rnd + 1}\n")
            for v in verdicts:
                if v["verdict"] != "accept":
                    f.write(f"### {v['critic']}\n")
                    for i in v["issues"]:
                        f.write(f"- {i}\n")

    # ------------------------------------------------------------------ risk tier and its gates
    def plan_sha(self) -> str:
        return hashlib.sha256(json.dumps(self.plan, sort_keys=True).encode("utf-8")).hexdigest()[:16] if self.plan else ""

    def assess_risk(self) -> dict:
        """The feature's tier: `risk:` in the requirements (or the default), raised by the paths the plan touches."""
        files = sorted({f for t in (self.plan or {}).get("tasks", []) for f in t.get("expected_files", [])})
        try:
            self.progress.risk = risk_mod.assess(parse_frontmatter(self.spec_text()), self.cfg, files)
        except risk_mod.RiskError as e:
            raise HaltRun("blocked", f"{self.spec_rel}: {e}")
        r = self.progress.risk
        if r.get("escalated_by"):
            self.log(f"risk tier raised to {r['effective']}: the plan touches {', '.join(r['escalated_by'][:4])}")
        self.sync_tier()
        return r

    def gate_plan(self) -> None:
        """Tiers with `plan_approval` stop here once: a human reads implementation-plan.md before any code exists."""
        if not self.plan:
            return
        if not self.progress.risk:
            self.assess_risk()
        if not self.progress.risk.get("gates", {}).get("plan_approval"):
            return
        if self.progress.tests_commit is not None:  # already past the gate (a run started before the tier was raised)
            return
        if self.progress.plan_approval.get("plan_sha") == self.plan_sha():
            return
        plan_rel = self.lay.rel(self.lay.plan_to_read(self.feature))
        raise HaltRun("plan_approval", f"risk tier {self.progress.risk['effective']}: read {plan_rel}, then "
                                       f"`semipilot go {self.feature}` (or `semipilot replan {self.feature} -m "
                                       f"\"<what to change>\"`)")

    def _load_for_gate(self, wanted: Optional[tuple], hint: str = "") -> None:
        """Switch to the feature's run branch and load its checkpoint and plan; `wanted` = the stop reasons the
        caller can act on (None = any)."""
        cp = self.find_checkpoint()
        if not cp or not self.git.branch_exists(cp[0]):
            raise PreflightError(f"'{self.feature}' has no run to act on. Start one with `semipilot go {self.feature}`.")
        branch = cp[0]
        if self.git.current_branch() != branch:
            if self.git.is_dirty():
                raise PreflightError(f"the run is on branch {branch}, but you are on {self.git.current_branch()} with "
                                     "uncommitted changes; commit or stash them first")
            self.git.checkout(branch)
            self.log(f"switched to the run branch {branch}")
        self.progress = Progress.load(self.progress_path)
        if wanted is not None and self.progress.stop_reason not in wanted:
            raise PreflightError(f"'{self.feature}' is not ready for that: its run stopped with "
                                 f"{self.progress.stop_reason or 'no stop reason'}"
                                 + (f" — {hint}" if hint else " (see `semipilot status`)"))
        plan_path = self.sdir() / "plan.json"
        src = plan_path if plan_path.exists() else self.lay.plan_json(self.feature)
        self.plan = json.loads(src.read_text(encoding="utf-8")) if src.exists() else None
        self.lock.from_json(self.progress.test_lock)

    def approve_plan(self) -> None:
        """Record a human's approval of the accepted plan (a `plan_approval` stop). `resume` then continues."""
        self._load_for_gate(("plan_approval",))
        self.check_approval_still_holds(self.progress.branch)
        if not self.plan:
            raise PreflightError("there is no plan to approve (plan.json is missing); `semipilot resume` plans again")
        self.progress.plan_approval = {"at": self.now().isoformat(), "plan_sha": self.plan_sha()}
        self.progress.save(self.progress_path)
        self.commit_state("plan approved")
        self.log(f"plan approved ({len(self.plan['tasks'])} tasks)")

    def request_replan(self, feedback: str) -> None:
        """A human read the plan and wants it changed: drop it and hand their words to the planner on `resume`."""
        self._load_for_gate(("plan_approval", "plan_rejected"))
        feedback = (feedback or "").strip()
        if not feedback:
            raise PreflightError("say what to change: `semipilot replan <feature> -m \"<what is wrong with the plan>\"`")
        self.rejections_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.rejections_path, "a", encoding="utf-8") as f:
            f.write(f"\n## {self.now().date()} — run {self.progress.run_id} — human review of the plan\n- {feedback}\n")
        for path in (self.sdir() / "plan.json", self.lay.plan_json(self.feature)):
            path.unlink(missing_ok=True)
        self.plan = None
        self.progress.tasks = []
        self.progress.plan_approval = {}
        self.progress.plan_feedback = feedback
        self.progress.replans = int(self.progress.replans or 0) + 1
        self.progress.stop_reason = "replan_requested"
        self.progress.save(self.progress_path)
        self.commit_state("plan sent back for replanning")
        self.log("plan dropped; the planner gets your feedback on resume")

    # ------------------------------------------------------------------ review
    def stage_review(self) -> None:
        """After the last task: one read-only reviewer call (review.py). Advice for the human, never a gate."""
        if self.progress.stop_reason not in ("completed", "completed_with_blocked"):
            return
        try:
            review_mod.run_reviewer(self)
        except Exception as e:  # noqa: BLE001 — the build is done; a broken reviewer must not turn it into a failure
            self.progress.warnings.append(f"reviewer failed: {e}")
            self.log(f"reviewer failed: {e}")
        self.save()

    def review_again(self) -> None:
        """Run the reviewer on an existing run branch (`semipilot review <feature> --agent`)."""
        self._load_for_gate(("completed", "completed_with_blocked", "task_review", "budget_exhausted"))
        if self.git.is_dirty():
            raise PreflightError("working tree is dirty; commit or stash before running the reviewer")
        self.progress.budget["usage_before_resume"] = self.progress.budget.get("usage") or {}
        self.progress.budget["cost_usd_before_resume"] = self.progress.budget.get("cost_usd", 0)
        self.progress.budget["cost_by_role_before_resume"] = dict(self.progress.budget.get("cost_by_role") or {})
        self.progress.budget["elapsed_min_before_resume"] = self.progress.budget.get("elapsed_min", 0)
        self.t_start = time.monotonic()
        self.make_runner()
        self.progress.review = {}
        review_mod.run_reviewer(self)
        self.save()
        self.write_report()
        self.commit_state("reviewer run again")

    # ------------------------------------------------------------------ tests first
    def stage_tests(self, crit: list[dict]) -> None:
        prompt = self.prompt("test-writer", spec_path=self.spec_rel, questions_path=self.questions_rel,
                             decisions_path=self.decisions_rel, criteria=crit,
                             plan_tasks=[{k: t[k] for k in ("id", "title", "expected_files", "acceptance_checks", "interfaces") if k in t}
                                         for t in self.plan["tasks"]],
                             test_patterns=self.cfg["tests"]["patterns"], scratch=self.scratch_rel, helpers=self.helpers_there(), helper_home=self.helper_home(),
                             **self.kl_context()) + self.bring_back_tests()
        self.write_tests(prompt, "test-writer")
        shared = self.shared_test_files()
        if shared:
            self.log("tests of several tasks in one file: " + ", ".join(shared) + " → the test-writer splits them")
            lines = [f"- `{f}`: " + "; ".join(f"{t} has {', '.join(refs)}" for t, refs in by.items()) for f, by in shared.items()]
            self.write_tests(prompt + SPLIT_TESTS.format(files="\n".join(lines)), "test-writer-split")
            shared = self.shared_test_files()
            new = [f for f in shared if self.git.show_file(self.progress.base_commit, f) is None]
            if new:
                self.reset_tree("tests of several tasks in one file")
                raise HaltRun("tests_shared", f"{new[0]} holds the tests of {' and '.join(shared[new[0]])}, also after a second try. "
                                              "The first of these tasks could never pass its checks")
        self.lock.lock()
        sha = self.git.commit(self.commit_message("acceptance tests (locked)", kind="test"), exclude=self.managed())
        self.progress.tests_commit = sha
        self.log(f"locked {len(self.lock.checksums)} test file(s) at {sha[:8]}")
        self.save()
        self.red_check(crit)
        self.save()

    def bring_back_tests(self) -> str:
        """The tests of an earlier try at this change, which got stuck and whose text was changed since (stage.py keeps that try
        in git). They come back into the tree. Returns what the test-writer has to know about them, "" without any."""
        ref, regex = f"refs/semipilot/kept/{self.feature}", self.tag_regex()
        try:
            old = json.loads(self.git.show_file(ref, self.lay.rel(self.progress_path)) or "{}")
        except ValueError:
            return ""
        at = old.get("tests_commit")
        if not at or not self.change or not self.git.is_ancestor(at, ref):
            return ""
        back = []
        for line in self.git.run("diff", "--name-status", "--relative", "--no-renames", "--diff-filter=AM", f"{at}~1", at, check=False).splitlines():
            f = line.partition("\t")[2]
            here, text = self.repo / f, self.git.show_bytes(ref, f)
            now = here.read_bytes() if here.exists() else None
            if text is None or not self.lock.matches(f) or now != self.git.show_bytes(f"{at}~1", f):
                continue  # somebody changed that file since: theirs counts
            here.parent.mkdir(parents=True, exist_ok=True)
            here.write_bytes(text)
            back.append(f)
        if not back:
            return ""
        folder = self.sdir() / "earlier-change"
        for f in self.git.run("ls-tree", "-r", "--name-only", ref, "--", self.spec_rel + "specs/", check=False).splitlines():
            to = folder / Path(f).relative_to(self.spec_rel)
            to.parent.mkdir(parents=True, exist_ok=True)
            to.write_bytes(self.git.show_bytes(ref, f) or b"")
        say = lambda c: {s.ref: (" ".join(s.name.split()), s.body) for s in c.scenarios(regex) if s.ref}  # noqa: E731
        was, new = say(openspec_mod.Change(self.repo, self.feature, folder)) if folder.is_dir() else {}, say(self.change)
        shutil.rmtree(folder, ignore_errors=True)
        lists = {"same": [r for r in new if was.get(r) == new[r]], "changed": [r for r in new if r in was and was[r] != new[r]],
                 "new": [r for r in new if r not in was], "gone": [r for r in was if r not in new]}
        why = [f"- {t['title']}: {t['blocked_reason']}" for t in old.get("tasks") or []
               if t.get("blocked_reason") and not str(t["blocked_reason"]).startswith("dependency ")]
        self.log(f"tests of the earlier try are back: {len(back)} file(s); " + ", ".join(f"{len(v)} {k}" for k, v in lists.items()))
        return EARLIER_TESTS.format(files="\n".join(f"- `{f}`" for f in back), why="\n".join(why) or "- (not recorded)",
                                    **{k: ", ".join(f"`{r}`" for r in v) or "none" for k, v in lists.items()})

    def helper_home(self) -> str:
        """Where a new test helper goes."""
        for d in ("tests/helpers", "test/helpers", "tests/support", "test/support"):
            if (self.repo / d).is_dir():
                return d + "/"
        return next((f"{d}/helpers/" for d in ("tests", "test") if (self.repo / d).is_dir()), "a folder `test-helpers/` next to the tests")

    def helpers_there(self) -> str:
        """The helpers of this project with what they offer, so that nobody has to look for them or writes them again."""
        out = []
        for f in self.git.run("ls-files", "--", ".", check=False).splitlines():
            if not self.lock.is_helper(f) or not (self.repo / f).exists():
                continue
            text = (self.repo / f).read_text(encoding="utf-8", errors="ignore")
            names = re.findall(r"^export (?:default )?(?:async )?(?:function\*?|const|class|type|interface) (\w+)|^(?:async )?(?:def|class|func) (\w+)",
                               text, re.MULTILINE)
            out.append(f"- `{f}`: " + (", ".join(a or b for a, b in names[:20]) or "(look inside)"))
        return "\n".join(out[:40]) or "(none yet)"

    def write_tests(self, prompt: str, label: str) -> None:
        """One call of the test-writer. Only its test files stay."""
        snap, scratch = self.local_snapshot(), self.repo / self.scratch_rel
        scratch.mkdir(parents=True, exist_ok=True)
        try:
            res = self.runner.run("test-writer", prompt, label)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        self.restore_local(snap, "the test-writer")
        self.guard_branch("the test-writer")
        q = blocked_question(res.text)
        if q:
            self.reset_tree("test-writer blocked")
            raise HaltRun("blocked", f"the test-writer needs an answer: {q}")
        changed = [f for f in self.git.changed_files(self.progress.base_commit) if not self.is_managed(f)]
        non_test = [f for f in changed if not self.lock.matches(f)]
        if non_test:
            self.git.restore_paths(self.progress.base_commit, non_test)
            self.progress.warnings.append(f"test-writer touched non-test files, reverted: {', '.join(non_test)}")
        self.enforce_protect(self.progress.base_commit, "the test-writer")
        self.drop_scratch_tests()

    def scratch_tests(self) -> list[str]:
        """New test files that prove nothing of this change: they hold tests, and none of them is named after a scenario. Once
        locked, such a file runs with the full suite forever, and nobody may change it. What a kept file imports stays, and so does
        a file without tests (a helper, a fixture) and the only one that mentions a ref at all."""
        checks = {str(c.get("name")) for c in self.cfg["checks"]}
        refs = {r for t in self.plan["tasks"] for r in t["acceptance_checks"]} - checks - {""}
        if not refs:
            return []
        text, named, found = {}, {}, re.compile("|".join(re.escape(r) for r in sorted(refs, key=len, reverse=True)))
        for f in self.git.changed_files(self.progress.base_commit):
            if not self.is_managed(f) and self.lock.matches(f) and (self.repo / f).is_file():
                text[f] = (self.repo / f).read_text(encoding="utf-8", errors="ignore")
                named[f] = set(found.findall("\n".join(l for l in text[f].splitlines() if TEST_LINE.search(l))))
        new = [f for f in text if self.git.show_file(self.progress.base_commit, f) is None]
        odd = [f for f in new if not named[f] and HAS_TEST.search(text[f])]
        odd = [f for f in odd if not set(found.findall(text[f])) - set().union(*named.values())]
        while True:  # a helper of a helper stays too
            kept = "\n".join(t for f, t in text.items() if f not in odd)
            used = [f for f in odd if re.search(rf"\b{re.escape(Path(f).name.split('.')[0])}\b", kept)]
            if not used:
                return sorted(odd)
            odd = [f for f in odd if f not in used]

    def drop_scratch_tests(self) -> None:
        odd = self.scratch_tests()
        for f in odd:
            (self.repo / f).unlink()
            for d in (self.repo / f).parents:  # and the folder that was made for it
                if d == self.repo or any(d.iterdir()):
                    break
                d.rmdir()
        if odd:
            self.log(f"removed {len(odd)} test file(s) that belong to no scenario: {', '.join(odd)}")
            self.progress.warnings.append(f"the test-writer left {len(odd)} test file(s) that belong to no scenario, removed before the tests were "
                                          f"locked: {', '.join(odd)}")

    @property
    def scratch_rel(self) -> str:
        """Where an agent may try something out: outside the project's tests, and ignored by git."""
        return self.lay.rel(self.lay.runs / "scratch") + "/"

    # Which task a test file belongs to: the acceptance refs its tests are named after.
    def refs_in(self, text: str) -> set[str]:
        """The plan's acceptance refs that name a test in this file; when no test does, those anywhere in it. A ref can be an
        ordinary word (`save`), and that word in a comment or a call makes it no test of that task. The longest ref
        counts: `test_add_twice` is not `test_add`."""
        checks = {str(c.get("name")) for c in self.cfg["checks"]}
        refs = {r for t in self.plan["tasks"] for r in t["acceptance_checks"]} - checks - {""}
        if not refs:
            return set()
        named = re.compile("|".join(re.escape(r) for r in sorted(refs, key=len, reverse=True)))
        tests = "\n".join(line for line in text.splitlines() if TEST_LINE.search(line))
        return set(named.findall(tests)) or set(named.findall(text))

    def refs_of_file(self, f: str) -> set[str]:
        if self.lock.is_helper(f):
            return set()
        try:
            return self.refs_in((self.repo / f).read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            return set()

    def shared_test_files(self) -> dict[str, dict[str, list[str]]]:
        """Files the test-writer wrote new tests of more than one task into: {file: {task: its refs}}. The first of those
        tasks would be checked with tests of code that does not exist yet. A ref that several tasks have is no problem as
        long as one task has all of the file's."""
        out = {}
        for f in self.git.changed_files(self.progress.base_commit):
            if self.is_managed(f) or not self.lock.matches(f) or not (self.repo / f).exists():
                continue
            new = self.refs_of_file(f) - self.refs_in(self.git.show_file(self.progress.base_commit, f) or "")
            if not new or any(new <= set(t["acceptance_checks"]) for t in self.plan["tasks"]):
                continue
            by, left = {}, set(new)
            for t in topo_sort(self.plan["tasks"]):
                mine = left & set(t["acceptance_checks"])
                if mine:
                    by[t["id"]] = sorted(mine)
                    left -= mine
            out[f] = by
        return out

    def own_test_files(self, task: dict) -> list[str]:
        """Locked test files that name one of this task's acceptance refs."""
        return [f for f in sorted(self.lock.checksums) if self.refs_of_file(f) & set(task["acceptance_checks"])]

    def red_check(self, crit: list[dict]) -> None:
        """Red before green: with no implementation yet, each task's locked tests must FAIL. A test that already
        passes proves nothing about the change (or the behaviour exists already) — a person has to read it.
        Also flags an acceptance ref that no locked test file names. `tests.red_check`: warn | halt | off."""
        mode = str(self.cfg["tests"].get("red_check", "warn")).lower()
        if mode in ("off", "false", "none"):
            return
        check_names = {str(c.get("name")) for c in self.cfg["checks"]}
        scoped = [c["name"] for c in self.cfg["checks"] if "{task_tests}" in str(c.get("cmd", ""))]
        all_text = ""
        for f in self.lock.checksums:
            try:
                all_text += (self.repo / f).read_text(encoding="utf-8", errors="ignore") + "\n"
            except OSError:
                pass
        missing = [c["ref"] for c in crit if c["ref"] not in check_names and c["ref"] not in all_text]
        if missing:
            self.progress.warnings.append("no locked test names the acceptance ref(s) " + ", ".join(missing)
                                          + " — nothing checks those criteria")
        green = []
        for t in topo_sort(self.plan["tasks"]):
            files = self.own_test_files(t)
            if not scoped or not files:
                self.progress.red_check[t["id"]] = "skipped"
                continue
            ok, _, _ = run_checks(self.cfg, self.repo, only=scoped, task_tests=files)
            self.progress.red_check[t["id"]] = "green" if ok else "red"
            if ok:
                green.append(t["id"])
                self.progress.warnings.append(f"{t['id']}: its locked tests ({', '.join(files)}) already pass before any "
                                              "implementation — REVIEW: they may not test the change")
        if self.code_dirty():  # a test run may leave files behind
            self.reset_tree("after the red check")
        if green:
            self.log(f"red check: tests of {', '.join(green)} pass before any implementation")
            if mode == "halt":
                raise HaltRun("tests_not_red", f"the locked tests of {', '.join(green)} pass before any implementation; "
                                               "read them, sharpen the criteria, then `semipilot go`")
        else:
            self.log("red check: every task's locked tests fail before the implementation, as they should")

    # ------------------------------------------------------------------ implement loop
    def budget_exhausted(self) -> Optional[str]:
        b = self.cfg["budget"]
        if self.progress.budget["iterations_used"] >= b["max_iterations"]:
            return "budget_exhausted: max_iterations"
        if self.elapsed_min() * 60 >= b["wall_clock_seconds"]:
            return "budget_exhausted: wall_clock"
        total = self.usage_summary().get("total") or {}
        cap = b.get("max_premium_requests")
        if cap and total.get("premium_requests", 0) >= cap:
            return f"budget_exhausted: max_premium_requests ({total['premium_requests']:g} of {cap:g})"
        cap = b.get("max_cost_usd")
        spent = usage_mod.estimated_cost({"total": total}, self.premium_price())
        if cap and spent is not None and spent >= cap:
            return f"budget_exhausted: max_cost_usd (${spent:.2f} of ${float(cap):.2f})"
        return None

    def stage_implement(self) -> None:
        by_id = {t["id"]: t for t in self.plan["tasks"]}
        for entry in self.progress.tasks:
            if entry["status"] == "done":
                continue
            task = by_id[entry["id"]]
            blocked_dep = next((d for d in task["depends_on"] if self.progress.task(d)["status"] != "done"), None)
            if blocked_dep:
                self.mark(entry, "blocked", f"dependency {blocked_dep} is not done")
                continue
            why = self.budget_exhausted()
            if why:
                self.progress.stop_reason = "budget_exhausted"
                self.progress.stop_detail = why
                self.log(f"stopping: {why}")
                break
            self.run_task(task, entry)
            self.save()
            if self.run_diff_exceeded():
                self.progress.stop_reason = "budget_exhausted"
                self.progress.stop_detail = "diff_cap_lines_per_run exceeded"
                break
            if self.stop_for_task_review(entry):
                break
        self.final_checks()

    def stop_for_task_review(self, entry: dict) -> bool:
        """Tiers with `task_review` stop after every finished task but the last (the end of the run is the review of
        the last one): a human reads that commit, then `resume` (accept) or `rollback` (reject)."""
        if not (self.progress.risk or {}).get("gates", {}).get("task_review"):
            return False
        if entry["status"] != "done" or entry.get("review") == "accepted":
            return False
        if all(t["status"] == "done" for t in self.progress.tasks):
            return False
        entry["review"] = "pending"
        self.progress.stop_reason = "task_review"
        self.progress.stop_detail = (f"risk tier {self.progress.risk['effective']}: {entry['id']} is done — read "
                                     f"`git show {(entry.get('commit') or '')[:8]}`, then `semipilot go {self.feature}` "
                                     f"(or `semipilot rollback {self.feature} {entry['id']}`)")
        self.log(f"stopping for your review of {entry['id']}")
        return True

    def run_task(self, task: dict, entry: dict) -> None:
        g = self.cfg["guardrails"]
        max_retries = self.cfg["budget"]["max_retries_per_task"]
        entry["status"] = "in_progress"
        base = self.last_good_commit()
        last_errors, seen = None, set()
        while entry["attempts"] < max_retries:
            if self.budget_exhausted():
                entry["status"] = "pending"
                return
            entry["attempts"] += 1
            self.progress.budget["iterations_used"] += 1
            label = f"{task['id']}-attempt{entry['attempts']}"
            self.log(f"{task['id']} {task['title']!r} attempt {entry['attempts']}/{max_retries}")
            prompt = self.prompt("implementer", task_json=task, task_id=task["id"], expected_files=task["expected_files"],
                                 spec_path=self.spec_rel, questions_path=self.questions_rel, decisions_path=self.decisions_rel,
                                 locked_tests=sorted(self.lock.checksums), errors=last_errors or "(first attempt — no previous errors)",
                                 look=screens.words(self.repo, self.cfg),
                                 **self.kl_context())
            snap = self.local_snapshot()
            why_esc = self.should_escalate("implementer", entry, max_retries)
            h = self.runner.harness
            h.escalated = bool(why_esc)
            if why_esc:
                entry["escalated"] = True
                rec = {"task": task["id"], "attempt": entry["attempts"], "model": h.model_for("implementer") or "(CLI default)",
                       "effort": h.effort_for("implementer") or "(CLI default)", "why": why_esc}
                self.progress.escalations.append(rec)
                self.log(f"{task['id']}: escalating ({why_esc}) → model {rec['model']}, effort {rec['effort']}")
            try:
                res = self.runner.run("implementer", prompt, label)
            finally:
                h.escalated = False
            self.save()
            self.guard_branch(f"the implementer ({task['id']})")
            touched_local = self.restore_local(snap, f"{task['id']}: the implementer")
            q = blocked_question(res.text)
            if q:
                self.reset_tree(f"{task['id']} blocked by a question")
                fixed, why = self.repair_test(task, entry, q)
                if fixed:  # asking was right and no try at the code
                    entry["attempts"] -= 1
                    base = self.last_good_commit()
                    last_errors = (f"You stopped because of a locked test: {q}\nAnother agent checked it and put the test right: {why}\n"
                                   "Your earlier changes were taken back: start this task again.")
                    continue
                if why:
                    q += f" (Another agent looked at the test and left it as it is: {why})"
                answer = self.ask_person(task["title"], q) if entry["attempts"] < max_retries else ""
                if answer:
                    last_errors = (f"You stopped and asked: {q}\nThe person answered, and this settles it: {answer}\n"
                                   "Your earlier changes were taken back: start this task again with that answer.")
                    continue
                self.mark(entry, "blocked", f"BLOCKED: {q}")
                return
            if res.timed_out:
                self.reset_tree(f"{task['id']} call timeout")
                last_errors = "previous attempt timed out"
                continue
            if touched_local:
                self.reset_tree(f"{task['id']} changed local files")
                last_errors = (f"You changed {', '.join(touched_local)}, which the user keeps local (git.local_paths); "
                               "those changes were reverted with your attempt. Build the task without touching them, or "
                               "answer `BLOCKED: <which file and why>`.")
                if entry.get("scope_violations", 0) >= 1:
                    self.mark(entry, "blocked", f"needs local file(s) changed: {', '.join(touched_local)}")
                    return
                entry["scope_violations"] = entry.get("scope_violations", 0) + 1
                continue
            viol = self.lock.violations()
            if viol:
                self.git.restore_paths(self.tests_at() or base, viol)
                self.progress.warnings.append(f"{task['id']}: implementer modified locked tests, reverted: {', '.join(viol)}")
                last_errors = f"You modified locked test files ({', '.join(viol)}). Those changes were reverted. Make the implementation satisfy the tests instead. If a test itself is wrong, so that no right implementation can pass it, stop with `BLOCKED: <test file, line, what is wrong>`: another agent checks that and can correct it."
                continue
            ok_scope, scope_msg, _ = self.enforce_scope(task, base)
            if not ok_scope:
                self.reset_tree(f"{task['id']} scope violation")
                self.progress.warnings.append(f"{task['id']}: scope violation: {scope_msg}")
                last_errors = f"Scope violation: {scope_msg}. Your attempt was reverted. Only touch: {', '.join(task['expected_files'])}."
                if entry.get("scope_violations", 0) >= 1:
                    self.mark(entry, "blocked", f"repeated scope violation: {scope_msg}")
                    return
                entry["scope_violations"] = entry.get("scope_violations", 0) + 1
                continue
            if scope_msg:
                self.progress.warnings.append(f"{task['id']}: {scope_msg}")
            self.enforce_protect(base, f"the implementer ({task['id']})")
            add, rem = self.git.diff_lines(base, exclude=self.managed())
            if add + rem > g["diff_cap_lines_per_task"]:
                self.reset_tree(f"{task['id']} diff cap")
                self.mark(entry, "blocked", f"diff of {add + rem} lines exceeds per-task cap {g['diff_cap_lines_per_task']}")
                return
            ok, errors, results = self.check_task(task)
            self.progress.check_results = results
            if ok:
                cards = self.check_cards(last=not any(t["status"] in ("pending", "blocked") for t in self.progress.tasks))
                if not cards:
                    self.commit_task(task, entry, base)
                    return
                ok, errors = False, cards
            if viol == [] and is_contract_error(errors, self.cfg) and entry["contract_fixes"] < self.cfg["budget"]["max_contract_fixes_per_task"]:
                entry["contract_fixes"] += 1
                if self.fix_test_contract(task, errors):
                    ok, errors, results = self.check_task(task)
                    if ok:
                        self.commit_task(task, entry, base)
                        return
            last_errors = errors
            if g["stuck_detection"]:
                sig = error_signature(errors)
                if sig in seen:
                    if entry["attempts"] < max_retries and self.should_escalate(
                            "implementer", {**entry, "stuck": True}, max_retries):
                        entry["stuck"] = True
                        self.log(f"{task['id']}: same error twice → one escalated attempt")
                        continue
                    self.log(f"{task['id']}: same error twice → stuck")
                    break
                seen.add(sig)
        if entry["status"] != "done":
            self.reset_tree(f"{task['id']} gave up")
            self.mark(entry, "blocked", self.summarize(last_errors))

    def ask_person(self, title: str, question: str) -> str:
        """A question an agent stopped with. Somebody who builds in the chat can answer it; "" = nobody does."""
        hook, t0 = self.cfg.get("_ask"), time.monotonic()
        answer = hook(title, question) if hook else ""
        self.t_start += time.monotonic() - t0  # waiting for a person is not working time
        return answer

    def checks(self, **kw) -> tuple[bool, str, list[dict]]:
        """The project's checks. When they fail because something they need is not running (`ready:`), that is settled
        first and they run again: it is not the code, so it must not cost an attempt."""
        got, hook = run_checks(self.cfg, self.repo, **kw), self.cfg.get("_ready")
        if got[0] or not hook:
            return got
        t0 = time.monotonic()
        settled = hook()
        self.t_start += time.monotonic() - t0
        return run_checks(self.cfg, self.repo, **kw) if settled else got

    def commit_task(self, task: dict, entry: dict, base: str) -> None:
        """One commit per verified task. For an OpenSpec change its `tasks.md` boxes are ticked in that same commit,
        so `openspec status` shows real progress and a rollback's revert takes the ticks back too."""
        covers = self.covers_of(task["id"]) if self.change else []
        if covers:
            self.change.tick(covers)
        sha = self.git.commit(self.commit_message(f"{task['title']} ({task['id']})"), exclude=self.managed())
        entry["commit"] = sha
        entry["diff"] = self.git.stat_between(base, sha, exclude=self.bookkeeping())
        self.mark(entry, "done")
        self.log(f"{task['id']} done → {sha[:8]}" + (f" (tasks.md {', '.join(covers)} ticked)" if covers else ""))

    def bookkeeping(self) -> list[str]:
        """Committed files that are the loop's bookkeeping, not the feature's code (tasks.md of a change)."""
        return [self.change.rel(self.change.dir / "tasks.md")] if self.change else []

    def written_tests(self) -> list[str]:
        """The test files the test-writer wrote or changed for this change."""
        at = self.progress.tests_commit
        out = self.git.run("diff", "--name-only", "--relative", f"{at}~1", at, check=False).splitlines() if at else []
        return [f for f in out if f in self.lock.checksums]

    def repair_test(self, task: dict, entry: dict, question: str) -> tuple[bool, str]:
        """The implementer stopped because of a locked test. An agent that did not write the code judges whether the test is
        wrong and only then corrects it. (was it corrected, what the agent says). Once per task; a person reads it in the report."""
        mine = self.written_tests()
        files = [f for f in mine if f in question] or [f for f in mine if Path(f).name in question]
        if not files or entry.get("test_repairs", 0) >= self.cfg["budget"]["max_contract_fixes_per_task"]:
            return False, ""
        entry["test_repairs"] = entry.get("test_repairs", 0) + 1
        self.log(f"{task['id']}: the implementer says a locked test is wrong ({', '.join(files)}) → test-fixer")
        good = self.last_good_commit()
        snap = self.local_snapshot()
        res = self.runner.run("test-fixer", self.prompt("test-repair", task_json=task, claim=question, tests=files, spec_path=self.spec_rel,
                                                        locked_tests=files), f"{task['id']}-testrepair")
        self.restore_local(snap, f"{task['id']}: the test-fixer")
        self.guard_branch(f"the test-fixer ({task['id']})")
        stray = [f for f in self.git.changed_files(good) if not self.is_managed(f) and f not in files]
        if stray:
            self.git.restore_paths(good, stray)
        self.enforce_protect(good, f"the test-fixer ({task['id']})")
        said = re.search(r"^\W*(REPAIRED|KEEP)\W*:\s*(.+)", res.text or "", re.MULTILINE)
        why = " ".join(said.group(2).split())[:400] if said else ""
        touched = [f for f in files if f in self.lock.violations()]
        lost = [f for f in touched if not (self.repo / f).exists()
                or self.refs_in(self.git.show_file(good, f) or "") - self.refs_of_file(f)]
        if not touched or lost or not said or said.group(1) != "REPAIRED":
            if touched:
                self.git.restore_paths(good, touched)
            return False, why or ("its correction removed a test, so it was taken back" if lost else "")
        self.lock.lock(list(self.lock.checksums))
        sha = self.git.commit(self.commit_message(f"correct a wrong locked test ({task['id']})", kind="test"), exclude=self.managed())
        self.progress.test_repairs.append({"task": task["id"], "files": touched, "why": why, "commit": sha})
        self.progress.warnings.append(f"{task['id']}: a locked test was wrong and was corrected in {sha[:8]} ({', '.join(touched)}): {why} "
                                      "— REVIEW: does it still test the scenario?")
        self.log(f"{task['id']}: {', '.join(touched)} corrected at {sha[:8]}")
        self.save()
        return True, why

    def fix_test_contract(self, task: dict, errors: str) -> bool:
        self.log(f"{task['id']}: contract error in locked tests → test-fixer")
        before = dict(self.lock.checksums)
        prompt = self.prompt("test-fixer", task_json=task, errors=errors, locked_tests=sorted(before), decisions_path=self.decisions_rel)
        snap = self.local_snapshot()
        self.runner.run("test-fixer", prompt, f"{task['id']}-testfix")
        self.restore_local(snap, f"{task['id']}: the test-fixer")
        self.guard_branch(f"the test-fixer ({task['id']})")
        impl_files = set(task["expected_files"])
        changed = [f for f in self.git.changed_files(self.last_good_commit()) if not self.is_managed(f)]
        bad = [f for f in changed if f not in before and f not in impl_files and not self.lock.matches(f)]
        if bad:
            self.git.restore_paths(self.last_good_commit(), bad)
        self.enforce_protect(self.last_good_commit(), f"the test-fixer ({task['id']})")
        touched = [f for f in before if (self.repo / f).exists() and hashlib.sha256((self.repo / f).read_bytes()).hexdigest() != before[f]]
        if not touched:
            return False
        add, rem = self.git.diff_lines(self.last_good_commit(), touched)
        self.progress.warnings.append(f"{task['id']}: test-fixer edited {', '.join(touched)} (+{add}/-{rem}) — REVIEW: contract fix, not an assertion change")
        self.lock.lock(list(before))
        return True

    def enforce_scope(self, task: dict, base: str) -> tuple[bool, str, list[str]]:
        g = self.cfg["guardrails"]
        changed = [f for f in self.git.changed_files(base) if not self.is_managed(f)]
        if self.change:
            spec = [f for f in changed if f == openspec_mod.OPENSPEC_DIR or f.startswith(openspec_mod.OPENSPEC_DIR + "/")]
            if spec:
                return False, (f"changed the OpenSpec change or specs ({', '.join(spec)}) — those are the approved "
                               "requirements, never code"), spec
        changed = [f for f in changed if not self.is_card(f)]
        expected = set(task["expected_files"])
        others = {f for t in self.plan["tasks"] if t["id"] != task["id"] for f in t["expected_files"]} - expected
        extra = [f for f in changed if f not in expected]
        new_tests = [f for f in extra if self.lock.matches(f) and f not in self.lock.checksums]
        if g.get("allow_new_test_files", True):
            extra = [f for f in extra if f not in new_tests]
        clash = [f for f in extra if f in others]
        if clash:
            return False, f"touched files owned by another task: {', '.join(clash)}", extra
        if len(extra) > g["scope_tolerance_extra_files"]:
            return False, f"{len(extra)} files outside expected_files (tolerance {g['scope_tolerance_extra_files']}): {', '.join(extra)}", extra
        msg = f"touched {len(extra)} file(s) outside scope (within tolerance): {', '.join(extra)}" if extra else ""
        if new_tests:
            msg = (msg + "; " if msg else "") + f"added new test files: {', '.join(new_tests)}"
        return True, msg, extra

    def refs_due(self, task: dict) -> set[str]:
        """The acceptance refs that have to pass now: this task's and those of the tasks already done."""
        due = {task["id"]} | {e["id"] for e in self.progress.tasks if e["status"] == "done"}
        return {r for t in self.plan["tasks"] if t["id"] in due for r in t["acceptance_checks"]}

    def task_tests(self, task: dict) -> list[str]:
        due, held = self.refs_due(task), self.held_tests(task)
        files = [f for f in sorted(self.lock.checksums) if f not in held and self.refs_of_file(f) & due]
        new = [f for f in self.git.changed_files(self.last_good_commit())
               if self.lock.matches(f) and f not in self.lock.checksums and not self.is_managed(f)]
        return files + new

    def held_tests(self, task: dict) -> dict[str, Optional[bytes]]:
        """The test files of this run that cannot pass yet, because they test tasks that are not built: {file: what is
        there during the check}. None = the file is left out. A file that was there before the run is checked as it was,
        until its last task is built. Only when an old test in it was changed, and a task with tests in it is due, nobody
        knows which version holds: then it is left out."""
        if not self.progress.tests_commit:
            return {}
        before = f"{self.progress.tests_commit}~1"
        written = self.git.run("diff", "--name-status", "--relative", "--no-renames", "--diff-filter=AM",
                               before, self.progress.tests_commit, check=False).splitlines()
        due, out = self.refs_due(task), {}
        for line in written:
            status, _, f = line.partition("\t")
            refs = self.refs_of_file(f) if f in self.lock.checksums else set()
            if not refs - due:  # everything in it is due, or it names nothing (a helper, a fixture)
                continue
            only_added = self.git.diff_lines_between(before, self.progress.tests_commit, f)[1] == 0
            out[f] = self.git.show_bytes(before, f) if status == "M" and (only_added or not refs & due) else None
            if refs & due:
                note = (f"{f} holds tests of several tasks: its new tests ran only when the last of them was built, so the "
                        "earlier tasks were committed without them")
                if note not in self.progress.warnings:
                    self.progress.warnings.append(note)
        return out

    @contextlib.contextmanager
    def without(self, files: dict[str, Optional[bytes]]):
        """Run the block without these files, or with other content in them. They are tracked: a run killed in between
        gets them back on resume."""
        away, moved = self.sdir() / "later-tests", []
        try:
            for f, instead in files.items():
                to = away / f
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(self.repo / f), str(to))
                moved.append((to, self.repo / f))
                if instead is not None:
                    (self.repo / f).write_bytes(instead)
            yield
        finally:
            for to, back in moved:
                back.parent.mkdir(parents=True, exist_ok=True)
                back.unlink(missing_ok=True)
                shutil.move(str(to), str(back))

    def check_task(self, task: dict) -> tuple[bool, str, list[dict]]:
        tests, held = self.task_tests(task), self.held_tests(task)
        left = tests or [f for f in self.lock.checksums if held.get(f, b"") is not None]
        only = None if left else [c["name"] for c in self.cfg["checks"] if "{task_tests}" not in str(c.get("cmd", ""))]
        with self.without(held):  # a test runner without a single test file fails: nothing to run is not a failure
            return self.checks(task_tests=tests, only=only) if only != [] else (True, "", [])

    def final_checks(self) -> None:
        if any(t["status"] != "done" for t in self.progress.tasks):
            return
        ok, errors, results = self.checks()
        if not ok and self.repair_last_run(errors):
            ok, errors, results = self.checks()
        self.progress.check_results = results
        self.progress.final_checks_passed = ok
        if not ok:
            self.progress.warnings.append("FINAL full-suite checks FAILED after all tasks passed individually: " + self.summarize(errors))
            self.log("final full-suite checks failed")

    def repair_last_run(self, errors: str) -> bool:
        """Every task is done and passed its own checks, and only the full run at the end fails. One try to put that right before the
        whole change is given up. It may touch the code of this change and the tests written for it, never a test that was there
        before. Kept only when the full run passes afterwards."""
        p = self.progress
        if p.final_repair or not int(self.cfg["budget"].get("final_repairs", 1) or 0) or self.budget_exhausted():
            return False
        good, mine = self.last_good_commit(), self.written_tests()
        files = sorted({f for t in self.plan["tasks"] for f in t["expected_files"]})
        self.log("the full run at the end fails: one try to repair it")
        snap = self.local_snapshot()
        res = self.runner.run("implementer", self.prompt("final-repair", errors=errors, files=files, tests=mine, spec_path=self.spec_rel,
                                                         tasks=[{k: t[k] for k in ("id", "title") if k in t} for t in self.plan["tasks"]],
                                                         **{k: v for k, v in self.kl_context().items() if k == "knowledge"}), "final-repair")
        self.restore_local(snap, "the final repair")
        self.guard_branch("the final repair")
        self.enforce_protect(good, "the final repair")
        base = p.tests_commit and f"{p.tests_commit}~1"
        old = {f for f in mine if base and self.git.show_file(base, f) is not None}
        changed = [f for f in self.git.changed_files(good) if not self.is_managed(f)]
        allowed = (set(files) | set(mine)) - old
        stray = [f for f in changed if f not in allowed and not self.is_card(f)]
        if stray:
            self.git.restore_paths(good, stray)
        changed = [f for f in changed if f not in stray]
        lost = [f for f in changed if f in mine and (not (self.repo / f).exists()
                                                     or self.refs_in(self.git.show_file(good, f) or "") - self.refs_of_file(f))]
        said = re.search(r"^\W*(REPAIRED|GIVE UP)\W*:\s*(.+)", res.text or "", re.MULTILINE)
        why = " ".join(said.group(2).split())[:400] if said else ""
        ok = bool(changed) and not lost and bool(said) and said.group(1) == "REPAIRED" and self.checks()[0]
        if not ok:
            p.final_repair = {"failed": why or ("it removed a test" if lost else "the full run still fails")}
            self.reset_tree("the final repair did not work")
            return False
        if any(f in mine for f in changed):
            self.lock.lock(list(self.lock.checksums))
        sha = self.git.commit(self.commit_message("repair what the full run found", kind="fix"), exclude=self.managed())
        p.final_repair = {"why": why, "files": changed, "commit": sha}
        p.warnings.append(f"every task was done and the full run failed; repaired in {sha[:8]} ({', '.join(changed)}): {why} — REVIEW: read this commit")
        self.log(f"repaired at {sha[:8]}: {', '.join(changed)}")
        self.save()
        return True

    def run_diff_exceeded(self) -> bool:
        total = sum((t["diff"] or {}).get("added", 0) + (t["diff"] or {}).get("removed", 0) for t in self.progress.tasks if t.get("diff"))
        return total > self.cfg["guardrails"]["diff_cap_lines_per_run"]

    def mark(self, entry: dict, status: str, reason: Optional[str] = None) -> None:
        entry["status"] = status
        entry["blocked_reason"] = reason if status == "blocked" else None
        if status == "blocked":
            self.log(f"{entry['id']} BLOCKED: {reason}")

    @staticmethod
    def summarize(errors: Optional[str]) -> str:
        return telling(errors) or "no attempts made"

    # ------------------------------------------------------------------ rollback
    def rollback(self, task_id: str) -> None:
        self.progress = Progress.load(self.progress_path)
        plan_path = self.sdir() / "plan.json"
        self.plan = json.loads((plan_path if plan_path.exists() else self.lay.plan_json(self.feature)).read_text(encoding="utf-8"))
        if self.git.is_dirty():
            raise PreflightError("working tree is dirty; refusing to rollback")
        dependents = set()

        def collect(tid: str) -> None:
            for t in self.plan["tasks"]:
                if tid in t["depends_on"] and t["id"] not in dependents:
                    dependents.add(t["id"])
                    collect(t["id"])

        collect(task_id)
        targets = [task_id] + [t["id"] for t in self.progress.tasks if t["id"] in dependents]
        done_entries = [self.progress.task(t) for t in targets if self.progress.task(t)["status"] == "done"]
        keep = [self.change.rel(self.change.dir / "tasks.md")] if self.change else None
        for e in reversed(done_entries):
            if not self.git.revert(e["commit"], keep_head=keep):
                raise RuntimeError(f"revert of {e['id']} ({e['commit'][:8]}) conflicted; resolve manually")
            self.log(f"reverted {e['id']} ({e['commit'][:8]})")
        for t in targets:
            e = self.progress.task(t)
            e.update({"status": "pending", "attempts": 0, "commit": None, "blocked_reason": None, "diff": None})
            e.pop("review", None)
        if self.progress.test_repairs:  # its commit may hold code that was just reverted; the tests are the same here
            self.progress.test_repairs[-1]["commit"] = self.git.head()
        self.progress.final_repair = {}  # what it repaired may be gone: the next full run decides again
        self.progress.review = {}
        self.progress.stop_reason = "rolled_back"
        if self.change and self.sync_ticks():  # untick exactly what was reverted, whatever the reverts left behind
            tasks_rel = self.change.rel(self.change.dir / "tasks.md")
            self.git.run("add", "--", tasks_rel)
            self.git.run("commit", "-q", "--no-verify", "-m",
                         self.commit_message(f"untick tasks.md for rolled-back {', '.join(targets)}", kind="chore"))
            self.log(f"tasks.md: unticked what {', '.join(targets)} delivered")
        self.progress.save(self.progress_path)
        self.write_report()
        self.commit_state()

    # ------------------------------------------------------------------ report
    def write_report(self) -> Path:
        p = self.progress
        out = self.report_path
        out.parent.mkdir(parents=True, exist_ok=True)
        done = [t for t in p.tasks if t["status"] == "done"]
        blocked = [t for t in p.tasks if t["status"] == "blocked"]
        pending = [t for t in p.tasks if t["status"] in ("pending", "in_progress")]
        L = [f"# Report — {p.feature}", "", f"- Run `{p.run_id}` on branch `{p.branch}`",
             f"- Stop reason: **{p.stop_reason or 'running'}**{(' — ' + p.stop_detail) if p.stop_detail else ''}",
             f"- Tasks: {len(done)} done, {len(blocked)} blocked, {len(pending)} pending", ""]
        if p.tasks:
            try:
                L += review_mod.packet(self)
            except Exception as e:  # noqa: BLE001 — never lose the report over its first section
                L += ["## 0. Review packet", "", f"_Could not be built: {e}_", ""]
        L += ["## 1. Assumptions (read these first)"]
        dec = self.decisions_text()
        L += [dec.strip() if "## D-" in dec else "_No assumptions logged — the spec answered everything the loop hit._", ""]
        L += ["## 2. Blocked tasks"]
        L += [f"- **{t['id']}** {t['title']} — {t['blocked_reason']} (attempts: {t['attempts']})" for t in blocked] or ["_None._"]
        L += ["", "## 3. Completed tasks"]
        L += [f"- **{t['id']}** {t['title']} — `{(t['commit'] or '')[:8]}`" for t in done] or ["_None._"]
        if pending:
            L += ["", "## 3b. Pending (not attempted / interrupted)"] + [f"- **{t['id']}** {t['title']}" for t in pending]
        L += ["", "## 4. Check results" + (" — final full suite" if p.final_checks_passed is not None else " (last task)")]
        L += [f"- {c['name']}: {'PASS' if c['passed'] else 'FAIL'} ({c['seconds']}s)" for c in p.check_results] or ["_No checks run._"]
        L += ["", "## 5. Diff stats"]
        L += [f"- {t['id']}: {t['diff']['files']} files, +{t['diff']['added']}/-{t['diff']['removed']}" for t in done if t.get("diff")] or ["_None._"]
        b = p.budget
        L += ["", "## 6. Budget", f"- Agent calls for implementation: {b.get('iterations_used', 0)} / {self.cfg['budget']['max_iterations']}",
              f"- Wall-clock: {b.get('elapsed_min', 0)} min / {self.cfg['budget']['wall_clock_seconds'] // 60} min"]
        if b.get("cost_usd"):
            L += [f"- Cost reported by the harness: ${b['cost_usd']:.2f} (all loop calls)"]
            if b.get("cost_by_role"):
                L += ["  - by role: " + ", ".join(f"{r} ${v:.2f}" for r, v in sorted(b["cost_by_role"].items(), key=lambda x: -x[1]))]
        used = b.get("usage") or {}
        if (used.get("total") or {}).get("calls"):
            price = self.premium_price()
            L += [f"- Agent usage (all loop calls): {usage_mod.describe(used['total'], price)}"]
            L += [f"  - {role}: {usage_mod.describe(r, price)}"
                  for role, r in sorted(used.get("by_role", {}).items(), key=lambda x: -x[1].get("seconds", 0))]
            t = used["total"]
            if not any(k in t for k in ("cost_usd", "premium_requests", "input_tokens")):
                L += ["  - The agent CLI reported no usage figures for these calls (time and call counts only); see "
                      "docs/configuration.md > Cost."]
            elif "premium_requests" in t and price is None:
                L += ["  - Set `cost.premium_request_usd` in .semipilot/config.yaml to see premium requests as dollars."]
        i = p.infra or {}
        L += ["", "## 7. Infrastructure", f"- Harness: {i.get('harness', '?')}",
              f"- Transient agent failures: {i.get('transient_failures', 0)}",
              f"- Time lost to outages: {i.get('total_outage_minutes', 0)} min", f"- Circuit breaker tripped: {i.get('breaker_tripped', False)}"]
        for e in p.escalations or []:
            L += [f"- Escalated {e['task']} attempt {e['attempt']} ({e['why']}): model {e['model']}, effort {e['effort']}"]
        L += ["", "## 8. Critic rejections"]
        rej = [(c["round"], v) for c in p.critique for v in c["verdicts"] if v["verdict"] != "accept"]
        L += [f"- round {r}: {v['critic']}: " + "; ".join(v["issues"]) for r, v in rej] or ["_None._"]
        warn = list(p.warnings)
        for role, d in sorted((p.denials or {}).items()):
            tools = f" ({', '.join(d['tools'])})" if d.get("tools") else ""
            warn.append(f"{role}: {d['denied']} tool call(s) in {d['calls']} call(s) refused by the permission rules"
                        f"{tools} — if the agent needed one, the way forward is in docs/protect.md (do that step "
                        "yourself, or widen `harnesses.<harness>.allow` / narrow `protect`)")
        L += ["", "## 9. Warnings"] + ([f"- {w}" for w in warn] or ["_None._"])
        L += ["", "## 10. Next steps", "",
              f"- Wrong assumption? `semipilot rollback {p.feature} T<n>` then fix the spec and `semipilot go {p.feature}`"
              f" (an edit to the change needs a new approval: `semipilot spec approve {p.feature}`)",
              f"- Blocked or interrupted? answer in the spec / decisions, then `semipilot go {p.feature}`",
              f"- Happy? review the diff, then `semipilot go {p.feature}` pushes the branch and opens a draft merge request (or open it "
                "yourself; the loop never pushes on its own). Draft below.", ""]
        if p.mr.get("url"):
            L[-2:-2] = [f"- Merge request: {p.mr['url']}"]
        L += ["## 11. PR description draft", "", f"### {p.feature}", ""]
        if self.plan:
            L += [f"- {t['title']}" for t in self.plan["tasks"] if self.progress.task(t["id"])["status"] == "done"]
        L += ["", f"OpenSpec change: `{self.spec_rel}` · Plan: `{self.lay.rel(self.lay.implementation_plan(self.feature))}` · Decisions: `{self.decisions_rel}`", "",
              f"Per-call logs: `{self.lay.rel(self.lay.runs)}/{p.run_id}/`", ""]
        out.write_text("\n".join(L), encoding="utf-8")
        return out
