"""OpenSpec adapter: read an OpenSpec change folder into what the loop needs, write approval and progress back.

A change is an OpenSpec change (`openspec/changes/<id>/`). OpenSpec owns it — proposal, spec deltas, design, tasks, the lifecycle and the lasting `openspec/specs/`. semiPilot
only reads it, adds files under the change's `semipilot/` subfolder, and ticks `tasks.md` boxes as tasks are verified.

    openspec/changes/<id>/
      .openspec.yaml              OpenSpec's own metadata (schema: semipilot)
      proposal.md                 Why / What Changes / Capabilities / Impact / ## Risk (+ optional `Delivery:`,
                                  `Tags:` and `Type:` lines)
      specs/<capability>/spec.md  deltas: `### Requirement:` blocks, `#### Scenario: <name> [check: <ref>]`
      design.md                   how (optional)
      tasks.md                    `- [ ] 1.1 ...` checklist, ticked by the loop as tasks are verified
      issue.md                    optional: `semipilot intake` output, source material for the proposal
      semipilot/                  everything semiPilot adds (archived with the change):
        approval.json             written on the human's `approve` by `semipilot spec approve` (content-hash pinned)
        verification.json         `semipilot verify`: the evidence of a change built interactively (no loop run)
        open-questions.md  implementation-plan.md  decisions.md  rejection-log.md  report.md
        implementation-progress.json  plan.json

This module never needs the `openspec` CLI to read a change (the files are plain Markdown); the CLI is used for
`openspec validate` in preflight and `openspec archive` (verified against OpenSpec 2.2: both keep `semipilot/`, and a
`[check: ...]` tag on a scenario heading survives the archive merge into `openspec/specs/`).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

OPENSPEC_DIR = "openspec"
CHANGES_DIR = "openspec/changes"
ARCHIVE = "archive"
SP_SUBDIR = "semipilot"
SCHEMA_NAME = "semipilot"
APPROVAL_FILE = "approval.json"
VERIFICATION_FILE = "verification.json"
# How a change is built: `loop` = `semipilot run` (the default); `interactive` = in an agent chat (or by hand), then
# proven with `semipilot verify`. Declared with a `Delivery:` line in proposal.md, so it is covered by the approval.
DELIVERY_MODES = ("loop", "interactive")
# The OpenSpec releases this semiPilot was tested with (`doctor` warns outside it): [min, max).
TESTED_MIN, TESTED_MAX = (2, 0, 0), (3, 0, 0)
DEFAULT_TAG_REGEX = r"\[check:\s*(?P<ref>[^\]]+)\]"

_DELTA = re.compile(r"^##\s+(ADDED|MODIFIED|REMOVED|RENAMED)\s+Requirements\s*$", re.IGNORECASE)
_REQ = re.compile(r"^###\s+Requirement:\s*(.+?)\s*$")
_SCEN = re.compile(r"^####\s+Scenario:\s*(.+?)\s*$")
_BOX = re.compile(r"^(\s*[-*]\s+)\[([^\]]*)\](\s+)(.*)$")
_ITEM_ID = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+")
_FACT = re.compile(r"^\s+[-*]\s+\**(Files|Checks|Creates|Needs)\**\s*:\**\s*(.*)$", re.IGNORECASE)


class OpenSpecError(Exception):
    pass


@dataclass
class Scenario:
    spec: str           # capability path relative to specs/ (e.g. `orders` or `identity/user-auth`)
    operation: str      # ADDED | MODIFIED
    requirement: str
    name: str           # scenario name without the tag
    ref: Optional[str]  # the check ref, None when untagged
    body: str           # the GIVEN / WHEN / THEN lines

    @property
    def label(self) -> str:
        return f"{self.spec} › {self.requirement} › {self.name}"

    def one_line(self, limit: int = 160) -> str:
        steps = " ".join(re.sub(r"^\s*[-*]\s*", "", l).replace("**", "") for l in self.body.splitlines() if l.strip())
        text = f"{self.label}: {steps}" if steps else self.label
        return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


@dataclass
class TaskItem:
    id: str         # `1.1` from `- [ ] 1.1 ...`, else `L<line>`
    text: str
    done: bool
    line: int       # 0-based line index in tasks.md
    body: str = ""  # the whole item: its line and those below it, without the facts
    facts: dict = field(default_factory=dict)  # what the build needs, from its `Files:`, `Checks:`, `Creates:` and `Needs:` lines


# ----------------------------------------------------------------------------- locating changes
def project_has_openspec(repo: Path) -> bool:
    return (Path(repo) / OPENSPEC_DIR / "config.yaml").exists() or (Path(repo) / CHANGES_DIR).is_dir()


def valid_id(change_id: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9._-]*", change_id or "")) and change_id != ARCHIVE


def active_dir(repo: Path, change_id: str) -> Optional[Path]:
    if not valid_id(change_id):
        return None
    d = Path(repo) / CHANGES_DIR / change_id
    return d if d.is_dir() and _looks_like_change(d) else None


def archived_dir(repo: Path, change_id: str) -> Optional[Path]:
    """The newest `openspec/changes/archive/<date>-<id>/` (OpenSpec prefixes the archive date)."""
    root = Path(repo) / CHANGES_DIR / ARCHIVE
    if not valid_id(change_id) or not root.is_dir():
        return None
    hits = sorted(p for p in root.iterdir() if p.is_dir() and (p.name == change_id or
                  re.fullmatch(r"\d{4}-\d{2}-\d{2}-" + re.escape(change_id), p.name)))
    return hits[-1] if hits else None


def _looks_like_change(d: Path) -> bool:
    return any((d / f).exists() for f in (".openspec.yaml", "proposal.md", "tasks.md")) or (d / "specs").is_dir() \
        or (d / "issue.md").exists()


def list_active(repo: Path) -> list[str]:
    root = Path(repo) / CHANGES_DIR
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and p.name != ARCHIVE and _looks_like_change(p))


def list_archived(repo: Path) -> list[tuple[str, Path]]:
    """(change id, folder) of every archived change."""
    root = Path(repo) / CHANGES_DIR / ARCHIVE
    if not root.is_dir():
        return []
    out = []
    for p in sorted(root.iterdir()):
        if p.is_dir():
            m = re.fullmatch(r"\d{4}-\d{2}-\d{2}-(.+)", p.name)
            out.append((m.group(1) if m else p.name, p))
    return out


def find(repo: Path, change_id: str, archived_ok: bool = True) -> Optional["Change"]:
    d = active_dir(repo, change_id) or (archived_dir(repo, change_id) if archived_ok else None)
    return Change(repo, change_id, d) if d else None


def project_schema(repo: Path) -> Optional[str]:
    cfg = Path(repo) / OPENSPEC_DIR / "config.yaml"
    if not cfg.exists():
        return None
    m = re.search(r"^schema:\s*['\"]?([A-Za-z0-9_-]+)", cfg.read_text(encoding="utf-8"), re.MULTILINE)
    return m.group(1) if m else None


# ----------------------------------------------------------------------------- one change
def _norm(text: str) -> str:
    return "\n".join(l.rstrip() for l in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")).strip() + "\n"


def _unticked(text: str) -> str:
    """tasks.md with every checkbox emptied: ticking progress must not invalidate the approval."""
    return "\n".join(_BOX.sub(lambda m: f"{m.group(1)}[ ]{m.group(3)}{m.group(4)}", l) for l in text.split("\n"))


class Change:
    def __init__(self, repo: Path, change_id: str, directory: Path):
        self.repo = Path(repo).resolve()
        self.id = change_id
        self.dir = Path(directory).resolve()
        self.sp_dir = self.dir / SP_SUBDIR

    # ------------------------------------------------------------------ basics
    def rel(self, p: Optional[Path] = None) -> str:
        return str((p or self.dir).relative_to(self.repo))

    @property
    def archived(self) -> bool:
        return self.dir.parent.name == ARCHIVE

    def _read(self, name: str) -> str:
        p = self.dir / name
        return p.read_text(encoding="utf-8") if p.exists() else ""

    @property
    def proposal(self) -> str:
        return self._read("proposal.md")

    @property
    def design(self) -> str:
        return self._read("design.md")

    @property
    def tasks_md(self) -> str:
        return self._read("tasks.md")

    def metadata(self) -> dict:
        out = {}
        for line in self._read(".openspec.yaml").splitlines():
            if ":" in line and not line.lstrip().startswith("#"):
                k, v = line.split(":", 1)
                out[k.strip()] = v.strip().strip("'\"")
        return out

    def schema(self) -> Optional[str]:
        return self.metadata().get("schema") or project_schema(self.repo)

    def uses_semipilot(self) -> bool:
        return self.schema() == SCHEMA_NAME

    def spec_files(self) -> list[Path]:
        root = self.dir / "specs"
        return sorted(root.rglob("*.md")) if root.is_dir() else []

    def domains(self) -> list[str]:
        """Capability paths the deltas touch (`specs/<path>/spec.md` → `<path>`)."""
        out = []
        for f in self.spec_files():
            d = str(f.parent.relative_to(self.dir / "specs")).replace(os.sep, "/")
            if d != "." and d not in out:
                out.append(d)
        return out

    # ------------------------------------------------------------------ proposal
    def _section(self, text: str, title: str) -> str:
        m = re.search(rf"^##\s+{title}\s*$(.*?)(?=^##\s|\Z)", text, re.MULTILINE | re.DOTALL | re.IGNORECASE)
        if not m:
            return ""
        return re.sub(r"<!--.*?-->", "", m.group(1), flags=re.DOTALL).strip()

    def risk(self) -> tuple[Optional[str], str]:
        """(`low` | `medium` | `high` | the raw word, the sentence after it) from `## Risk`; (None, '') when absent."""
        body = self._section(self.proposal, "Risk")
        # the optional one-line fields (`Delivery:`, `Tags:`, `Type:`) may sit in this section; they are not the note
        body = "\n".join(l for l in body.splitlines()
                         if not re.match(r"^\s*[-*]?\s*\**(Delivery|Tags|Type|Takes off the list)\**\s*:", l, re.IGNORECASE)).strip()
        if not body:
            return None, ""
        first = body.strip().splitlines()[0].strip().lstrip("-* ").replace("**", "")
        m = re.match(r"`?([A-Za-z]+)`?\s*(?:[—–:\-]+\s*)?(.*)$", first)
        if not m:
            return None, body
        note = (m.group(2) + " " + " ".join(l.strip() for l in body.strip().splitlines()[1:])).strip()
        return m.group(1).lower(), note

    def tags_override(self) -> Optional[list[str]]:
        """The proposal's `Tags:` line (the escape hatch over spec domains), None when absent."""
        m = re.search(r"^\s*[-*]?\s*\**Tags\**\s*:\s*(.+)$", self.proposal, re.MULTILINE | re.IGNORECASE)
        if not m:
            return None
        return [t.strip().strip("`*_") for t in re.split(r"[,\s]+", m.group(1)) if t.strip().strip("`*_")]

    def tags(self) -> list[str]:
        """Knowledge-layer tags: the last segment of every touched spec domain, plus/overridden by `Tags:`.
        A `Tags:` line starting with `+` adds to the domains (`Tags: + billing`); otherwise it replaces them."""
        derived = [d.rsplit("/", 1)[-1] for d in self.domains()]
        over = self.tags_override()
        if over is None:
            return list(dict.fromkeys(derived))
        if over and over[0] == "+":
            return list(dict.fromkeys(derived + over[1:]))
        if over and over[0].startswith("+"):
            return list(dict.fromkeys(derived + [over[0][1:]] + over[1:]))
        return list(dict.fromkeys(over))

    def delivery(self) -> tuple[str, str]:
        """(mode, reason) from the proposal's `Delivery:` line — `Delivery: interactive — a one-line copy fix`.
        ("loop", "") when absent. The mode is returned lower-cased as written, so a typo is reported, not defaulted."""
        m = re.search(r"^\s*[-*]?\s*\**Delivery\**\s*:\s*`?([A-Za-z]+)`?\s*(?:[—–:\-]+\s*)?(.*)$", self.proposal,
                      re.MULTILINE | re.IGNORECASE)
        if not m:
            return "loop", ""
        return m.group(1).lower(), m.group(2).strip()

    def interactive(self) -> bool:
        return self.delivery()[0] == "interactive"

    def kind(self) -> str:
        """Conventional-commit type for the run branch and commits: a `Type:` line in the proposal, else feat."""
        m = re.search(r"^\s*[-*]?\s*\**Type\**\s*:\s*`?([a-z]+)`?", self.proposal, re.MULTILINE | re.IGNORECASE)
        return m.group(1).lower() if m else "feat"

    def covers(self) -> list[str]:
        """What this change takes off the list of things left for later: `Takes off the list: One title; another`."""
        m = re.search(r"^\s*[-*]?\s*\**Takes off the list\**\s*:\**\s*(.+)$", self.proposal, re.MULTILINE | re.IGNORECASE)
        return [t.strip().strip('"`') for t in m.group(1).split(";") if t.strip()] if m else []

    def title(self) -> str:
        m = re.search(r"^#\s+(?:Proposal\s*[:—–-]\s*)?(.+?)\s*$", self.proposal, re.MULTILINE)
        t = m.group(1).strip() if m else ""
        if not t or t.lower() == "proposal":
            t = self.id.replace("-", " ").replace("_", " ")
            t = t[:1].upper() + t[1:]
        return t

    def issue(self) -> dict:
        """Frontmatter of `issue.md` (from `semipilot intake`), {} when absent."""
        text = self._read("issue.md")
        m = re.match(r"^---\s*\n(.*?)\n---", text, re.DOTALL)
        out = {}
        for line in (m.group(1).splitlines() if m else []):
            if ":" in line:
                k, v = line.split(":", 1)
                out[k.strip()] = v.strip()
        return out

    # ------------------------------------------------------------------ spec deltas
    def scenarios(self, tag_regex: str = DEFAULT_TAG_REGEX) -> list[Scenario]:
        tag = re.compile(tag_regex, re.IGNORECASE)
        out: list[Scenario] = []
        for f in self.spec_files():
            spec = str(f.parent.relative_to(self.dir / "specs")).replace(os.sep, "/")
            op, req, cur = None, None, None
            for raw in f.read_text(encoding="utf-8").splitlines():
                line = raw.rstrip()
                m = _DELTA.match(line)
                if m:
                    op, req, cur = m.group(1).upper(), None, None
                    continue
                if line.startswith("## "):
                    op, req, cur = None, None, None
                    continue
                m = _REQ.match(line)
                if m:
                    req, cur = m.group(1), None
                    continue
                m = _SCEN.match(line)
                if m and op in ("ADDED", "MODIFIED") and req:
                    name = m.group(1)
                    t = tag.search(name)
                    cur = Scenario(spec, op, req, tag.sub("", name).strip(), t.group("ref").strip() if t else None, "")
                    out.append(cur)
                    continue
                if line.startswith("#"):
                    cur = None
                    continue
                if cur is not None and line.strip():
                    cur.body = (cur.body + "\n" + line.strip()).strip()
        return out

    def spec_changes(self) -> list[tuple[str, str, str]]:
        """(operation, capability, requirement) for every requirement the deltas add, modify, remove or rename."""
        out = []
        for f in self.spec_files():
            spec = str(f.parent.relative_to(self.dir / "specs")).replace(os.sep, "/")
            op = None
            for line in f.read_text(encoding="utf-8").splitlines():
                m = _DELTA.match(line.rstrip())
                if m:
                    op = m.group(1).upper()
                    continue
                if line.startswith("## "):
                    op = None
                    continue
                m = _REQ.match(line.rstrip())
                if m and op:
                    out.append((op, spec, m.group(1)))
                elif op == "RENAMED":
                    r = re.match(r"^\s*-?\s*\**FROM\**:?\s*(.+?)\s*$", line, re.IGNORECASE)
                    if r:
                        out.append((op, spec, r.group(1).replace("### Requirement:", "").strip("` ")))
        return out

    # ------------------------------------------------------------------ tasks.md
    def task_items(self) -> list[TaskItem]:
        items: list[TaskItem] = []
        fact = None
        for i, line in enumerate(self.tasks_md.split("\n")):
            m = _BOX.match(line)
            if not m:
                if line.startswith("#"):
                    fact = None
                elif items and line[:1].isspace() and line.strip():
                    f = _FACT.match(line)
                    if f:
                        fact = f.group(1).lower()
                        items[-1].facts[fact] = f.group(2).strip()
                    elif fact and not re.match(r"^\s+[-*]\s", line):
                        items[-1].facts[fact] += " " + line.strip()
                    elif fact and fact == "creates" and re.match(r"^\s+[-*]\s+`", line):
                        items[-1].facts[fact] += " " + line.strip()
                    else:
                        fact = None
                        items[-1].body += "\n" + line.strip()
                continue
            fact = None
            text = m.group(4).strip()
            idm = _ITEM_ID.match(text)
            items.append(TaskItem(idm.group(1) if idm else f"L{i + 1}", text, m.group(2).strip().lower() == "x", i,
                                  text[idm.end():] if idm else text))
        return items

    def set_done(self, done_ids: set) -> bool:
        """Tick exactly the items in `done_ids` (others unticked). Returns True when tasks.md changed."""
        path = self.dir / "tasks.md"
        if not path.exists():
            return False
        text = path.read_text(encoding="utf-8")
        lines = text.split("\n")
        by_line = {it.line: it for it in self.task_items()}
        for i, it in by_line.items():
            m = _BOX.match(lines[i])
            lines[i] = f"{m.group(1)}[{'x' if it.id in done_ids else ' '}]{m.group(3)}{m.group(4)}"
        new = "\n".join(lines)
        if new != text:
            path.write_text(new, encoding="utf-8")
            return True
        return False

    def tick(self, ids) -> bool:
        current = {it.id for it in self.task_items() if it.done}
        return self.set_done(current | set(ids))

    # ------------------------------------------------------------------ approval
    def hashed_files(self) -> list[Path]:
        files = [self.dir / n for n in ("proposal.md", "design.md", "tasks.md") if (self.dir / n).exists()]
        return files + self.spec_files()

    def file_hashes(self) -> dict:
        out = {}
        for f in self.hashed_files():
            text = f.read_text(encoding="utf-8")
            if f.name == "tasks.md" and f.parent == self.dir:
                text = _unticked(text)
            out[str(f.relative_to(self.dir)).replace(os.sep, "/")] = hashlib.sha256(_norm(text).encode()).hexdigest()
        return out

    def content_hash(self) -> str:
        h = hashlib.sha256()
        for k, v in sorted(self.file_hashes().items()):
            h.update(f"{k}\0{v}\n".encode())
        return h.hexdigest()

    @property
    def approval_path(self) -> Path:
        return self.sp_dir / APPROVAL_FILE

    def approval(self) -> Optional[dict]:
        if not self.approval_path.exists():
            return None
        try:
            return json.loads(self.approval_path.read_text(encoding="utf-8"))
        except ValueError:
            return {"invalid": True}

    def write_approval(self, by: str, risk: Optional[str], verdict: str = "APPROVED", note: str = "",
                       now: Optional[dt.datetime] = None) -> Path:
        now = now or dt.datetime.now(dt.timezone.utc)
        mode, reason = self.delivery()
        data = {"version": 1, "change": self.id, "approved_by": by, "approved_at": now.isoformat(timespec="seconds"),
                "risk": risk, "delivery": mode, "critic_verdict": verdict, "hash": self.content_hash(),
                "files": self.file_hashes()}
        if reason:
            data["delivery_reason"] = reason
        if note:
            data["note"] = note
        self.sp_dir.mkdir(parents=True, exist_ok=True)
        self.approval_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return self.approval_path

    def approval_problems(self) -> list[str]:
        """Why the approval does not hold ([] = it does): missing, unreadable, or the files changed since."""
        a = self.approval()
        if a is None:
            return [f"not approved: {self.rel(self.approval_path)} is missing"]
        if a.get("invalid") or not a.get("hash"):
            return [f"{self.rel(self.approval_path)} is not a valid approval (write it with `semipilot spec approve {self.id}`)"]
        if a.get("hash") == self.content_hash():
            return []
        old, new = a.get("files") or {}, self.file_hashes()
        changed = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
        return [f"changed after approval: {', '.join(changed) or '(files differ)'} — an edit after approval needs a "
                f"new approval (`semipilot spec critique {self.id}`, then `semipilot spec approve {self.id}`)"]

    # ------------------------------------------------------------------ interactive delivery
    @property
    def verification_path(self) -> Path:
        return self.sp_dir / VERIFICATION_FILE

    def verification(self) -> Optional[dict]:
        if not self.verification_path.exists():
            return None
        try:
            return json.loads(self.verification_path.read_text(encoding="utf-8"))
        except ValueError:
            return {"invalid": True}

    # ------------------------------------------------------------------ for the loop
    def requirements_text(self, tag_regex: str = DEFAULT_TAG_REGEX) -> str:
        """The change as the one text the orchestrator reads (in memory only): frontmatter
        (status, risk, type, issue), the title, the tags and one tagged acceptance criterion per scenario."""
        risk, _ = self.risk()
        status = "approved" if not self.approval_problems() else "draft"
        fm = [f"feature: {self.id}", f"status: {status}", f"type: {self.kind()}"]
        if risk:
            fm.append(f"risk: {risk}")
        iss = self.issue()
        if iss.get("issue"):
            fm.append(f"issue: {iss['issue']}")
        if iss.get("number"):
            fm.append(f"number: {iss['number']}")
        L = ["---", *fm, "---", f"# Requirement: {self.title()}", "",
             f"OpenSpec change `{self.rel()}/`: proposal.md, specs/, design.md, tasks.md.", ""]
        tags = self.tags()
        if tags:
            L += ["## Knowledge References", f"- Tags: {', '.join(tags)}", ""]
        L += ["## Acceptance criteria"]
        for s in self.scenarios(tag_regex):
            text = s.one_line(220).replace("[", "(").replace("]", ")")
            L.append(f"- {text}" + (f" [check: {s.ref}]" if s.ref else ""))
        return "\n".join(L) + "\n"

    def scenario_for(self, ref: str, tag_regex: str = DEFAULT_TAG_REGEX) -> Optional[Scenario]:
        return next((s for s in self.scenarios(tag_regex) if s.ref == ref), None)


# ----------------------------------------------------------------------------- the CLI
def cli(cfg: dict) -> list[str]:
    cmd = (cfg.get("openspec") or {}).get("command") or "openspec"
    return shlex.split(cmd) if isinstance(cmd, str) else list(cmd)


def cli_available(cfg: dict) -> bool:
    exe = cli(cfg)[0]
    return shutil.which(exe) is not None or Path(exe).is_file()


def run_cli(cfg: dict, repo: Path, *args: str, timeout: int = 300) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.setdefault("OPENSPEC_TELEMETRY", "0")  # semiPilot's own calls send nothing
    env.setdefault("NO_COLOR", "1")
    try:
        return subprocess.run([*cli(cfg), *args], cwd=repo, capture_output=True, text=True, env=env, timeout=timeout,
                              stdin=subprocess.DEVNULL)
    except FileNotFoundError as e:
        raise OpenSpecError(f"the OpenSpec CLI is not installed (`{cli(cfg)[0]}`): {e}. Install it with "
                            "`npm i -g @fission-ai/openspec`, or set `openspec.command` to the standalone binary.")


def version(cfg: dict, repo: Path) -> Optional[str]:
    try:
        r = run_cli(cfg, repo, "--version", timeout=60)
    except (OpenSpecError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"(\d+\.\d+\.\d+)", r.stdout + r.stderr)
    return m.group(1) if r.returncode == 0 and m else None


def parse_version(v: str) -> Optional[tuple]:
    m = re.match(r"(\d+)\.(\d+)\.(\d+)", v or "")
    return tuple(int(x) for x in m.groups()) if m else None


def tested(v: Optional[str]) -> bool:
    t = parse_version(v or "")
    return bool(t and TESTED_MIN <= t < TESTED_MAX)


def tested_range() -> str:
    return f">={'.'.join(map(str, TESTED_MIN))} <{'.'.join(map(str, TESTED_MAX))}"


def new_change(cfg: dict, repo: Path, change_id: str, schema: str = SCHEMA_NAME) -> Path:
    """An empty change folder, as `openspec new change <id> --schema <schema>` makes it (falls back to writing
    `.openspec.yaml` when the CLI is missing). An existing change folder is reused."""
    if not valid_id(change_id):
        raise OpenSpecError(f"'{change_id}' is not a valid change id (lowercase letters, digits, hyphens)")
    d = Path(repo) / CHANGES_DIR / change_id
    if (d / ".openspec.yaml").exists():
        return d
    if cli_available(cfg) and not d.exists():
        r = run_cli(cfg, repo, "new", "change", change_id, "--schema", schema)
        if r.returncode == 0 and (d / ".openspec.yaml").exists():
            return d
    d.mkdir(parents=True, exist_ok=True)
    (d / ".openspec.yaml").write_text(f"schema: {schema}\ncreated: {dt.date.today().isoformat()}\n", encoding="utf-8")
    return d


def validate(cfg: dict, repo: Path, change_id: str) -> tuple[bool, str]:
    args = ["validate", change_id, "--type", "change"]
    if (cfg.get("openspec") or {}).get("strict"):
        args.append("--strict")
    r = run_cli(cfg, repo, *args)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def archive(cfg: dict, repo: Path, change_id: str, skip_specs: bool = False) -> tuple[bool, str]:
    args = ["archive", change_id, "--yes"] + (["--skip-specs"] if skip_specs else [])
    r = run_cli(cfg, repo, *args)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


# ----------------------------------------------------------------------------- static checks
TIERS = ("low", "medium", "high")
MAX_TASKS = 8


def static_problems(change: "Change", tag_regex: str = DEFAULT_TAG_REGEX) -> list[str]:
    """What keeps a change from being approvable, checked without any model: the schema, a tag on every scenario,
    unique refs, a risk tier. ([] = approvable as far as a script can tell; the critic judges the rest.)"""
    out = []
    if not change.uses_semipilot():
        out.append(f"schema is '{change.schema() or 'spec-driven'}', not 'semipilot'")
    if not (change.dir / "proposal.md").exists():
        out.append("no proposal.md")
    scen = change.scenarios(tag_regex)
    if not scen:
        out.append("no scenario under ADDED or MODIFIED requirements")
    for s in scen:
        if not s.ref:
            out.append(f"untagged scenario: {s.label}")
    refs = [s.ref for s in scen if s.ref]
    for r in sorted({r for r in refs if refs.count(r) > 1}):
        out.append(f"check ref used by more than one scenario: {r}")
    tier, note = change.risk()
    if tier is None:
        out.append("proposal.md has no `## Risk` section (low | medium | high + one sentence)")
    elif tier not in TIERS:
        out.append(f"## Risk: {tier!r} is not one of {', '.join(TIERS)}")
    elif not note:
        out.append("## Risk names a tier but not what the tests would not catch")
    out += delivery_problems(change)
    return out


def delivery_problems(change: "Change") -> list[str]:
    """The `Delivery:` line against the risk tier: `interactive` is allowed for `low`, for `medium` only with a
    reason, never for `high` (the loop's guarantees are what a high-risk change needs)."""
    mode, reason = change.delivery()
    if mode not in DELIVERY_MODES:
        return [f"Delivery: {mode!r} is not one of {', '.join(DELIVERY_MODES)}"]
    if mode != "interactive":
        return []
    tier, _ = change.risk()
    if tier == "high":
        return ["Delivery: interactive is not allowed for a high-risk change — build it with `semipilot go`"]
    if tier == "medium" and not reason:
        return ["Delivery: interactive on a medium-risk change needs a reason on the same line "
                "(`Delivery: interactive — <why the loop is not worth it here>`)"]
    return []


def size_notes(change: "Change") -> list[str]:
    """Advisory sizing (the planner enforces files per task itself)."""
    n = len(change.task_items())
    return [f"tasks.md has {n} items (more than ~{MAX_TASKS}): consider a first slice and a second change"] if n > MAX_TASKS else []
