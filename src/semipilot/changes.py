"""OpenSpec change lifecycle commands: `semipilot spec approve`, `semipilot archive`, `semipilot migrate`.

    /openspec-propose ─▶ /semipilot-spec-critic ─▶ semipilot spec approve ─▶ semipilot run ─▶ review ─▶ mr ─▶ merge
                                                   (hash-pinned approval)                                    │
                                                                       semipilot archive ◀────────────────────┘
                                                                       (openspec archive + an eval task)
"""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from . import openspec as osm
from .config import Layout


class ChangeError(Exception):
    pass


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def who(repo: Path) -> str:
    name = _git(repo, "config", "user.name")
    email = _git(repo, "config", "user.email")
    return f"{name} <{email}>" if name and email else (name or email or "unknown")


# ----------------------------------------------------------------------------- approve
def approve(repo: Path, cfg: dict, change_id: str, by: Optional[str] = None, verdict: str = "APPROVED",
            note: str = "", now: Optional[dt.datetime] = None) -> tuple[Path, list[str]]:
    """Record the human's approval of a change: refuse what a script can already see is unprovable, run
    `openspec validate` when configured, then write semipilot/approval.json with the content hash.
    Returns (approval path, advisory notes)."""
    c = osm.find(repo, change_id, archived_ok=False)
    if not c:
        raise ChangeError(f"no active OpenSpec change '{change_id}' (openspec/changes/{change_id}/)")
    if verdict.upper() != "APPROVED":
        raise ChangeError(f"the critic's verdict is {verdict!r}: only an APPROVED change can be approved — revise "
                          "it with OpenSpec and run the critic again")
    regex = cfg["preflight"]["criterion_tag_regex"]
    problems = osm.static_problems(c, regex)
    if problems:
        raise ChangeError("not approvable yet:\n  - " + "\n  - ".join(problems))
    osc = cfg.get("openspec") or {}
    if osc.get("validate", True):
        if not osm.cli_available(cfg):
            raise ChangeError(f"the OpenSpec CLI (`{osm.cli(cfg)[0]}`) is not installed; install it, or set "
                              "`openspec.validate: false` in .semipilot/config.yaml")
        ok, out = osm.validate(cfg, repo, change_id)
        if not ok:
            raise ChangeError(f"`openspec validate {change_id}` failed:\n{out[-1500:]}")
    tier, _ = c.risk()
    path = c.write_approval(by or who(repo), tier, verdict="APPROVED", note=note, now=now)
    return path, osm.size_notes(c)


def approval_status(repo: Path, change_id: str) -> tuple[bool, str]:
    c = osm.find(repo, change_id)
    if not c:
        return False, f"no OpenSpec change '{change_id}'"
    probs = c.approval_problems()
    if probs:
        return False, probs[0]
    a = c.approval() or {}
    return True, f"approved by {a.get('approved_by')} at {a.get('approved_at')} (risk {a.get('risk')}, hash {a['hash'][:12]})"


# ----------------------------------------------------------------------------- archive
def run_checkpoint(c: "osm.Change") -> Optional[dict]:
    p = c.sp_dir / "implementation-progress.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return None


def archive(repo: Path, cfg: dict, change_id: str, plain: bool = False, log=print) -> Path:
    """`openspec archive <id>` after the merge — refused for a semipilot change without a completed run, so
    unverified work cannot silently become part of the lasting specs. Returns the archived folder."""
    c = osm.find(repo, change_id, archived_ok=False)
    if not c:
        done = osm.archived_dir(repo, change_id)
        raise ChangeError(f"'{change_id}' is already archived ({done.relative_to(repo)})" if done else
                          f"no active OpenSpec change '{change_id}'")
    if c.uses_semipilot() and not plain:
        cp = run_checkpoint(c)
        if not cp or str(cp.get("run_id", "")).startswith("preflight-"):
            raise ChangeError(f"'{change_id}' has no semipilot run on this branch ({c.rel(c.sp_dir)}/"
                              "implementation-progress.json). Merge the run branch first, then archive on the base "
                              "branch — or pass --plain to archive it without the semipilot steps.")
        if cp.get("stop_reason") != "completed":
            raise ChangeError(f"the semipilot run of '{change_id}' did not complete (stop reason: "
                              f"{cp.get('stop_reason') or 'none'}); finish it, or pass --plain")
        here = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
        if cp.get("branch") and here == cp.get("branch"):
            raise ChangeError(f"you are on the run branch {here}: archive after the merge, on the base branch "
                              f"({cp.get('base_branch') or 'main'})")
    elif not c.uses_semipilot():
        log(f"note: '{change_id}' is a plain OpenSpec change (schema {c.schema() or 'spec-driven'}): archived "
            "without semipilot steps")
        plain = True
    if not osm.cli_available(cfg):
        raise ChangeError(f"the OpenSpec CLI (`{osm.cli(cfg)[0]}`) is needed to archive (it merges the deltas "
                          "into openspec/specs/)")
    ok, out = osm.archive(cfg, repo, change_id)
    if out:
        log(out)
    if not ok:
        raise ChangeError(f"`openspec archive {change_id}` failed (nothing was changed by semipilot)")
    moved = osm.archived_dir(repo, change_id)
    if not moved:
        raise ChangeError(f"`openspec archive {change_id}` reported success but no archived folder was found")
    return moved


# ----------------------------------------------------------------------------- migrate (v7 → change)
def _sections(text: str) -> dict:
    out, cur = {}, None
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            cur = m.group(1).strip().lower()
            out[cur] = []
            continue
        if cur is not None:
            out[cur].append(line)
    return {k: "\n".join(v).strip() for k, v in out.items()}


def _pick(sections: dict, *names: str) -> str:
    for n in names:
        for k, v in sections.items():
            if n in k and v:
                return v
    return ""


def _scenario_name(text: str) -> str:
    words = re.sub(r"[`*_]", "", text).split()
    name = " ".join(words[:8])
    return (name[:1].upper() + name[1:]).rstrip(".,;:") or "Scenario"


def migrate(repo: Path, cfg: dict, slug: str, force: bool = False, now: Optional[dt.datetime] = None) -> Path:
    """Turn a v7 feature (`.semipilot/features/<slug>/requirements.md`) into an OpenSpec change with the semipilot
    schema. The result is a draft: review it, then approve it again with /semipilot-spec-critic."""
    from .orchestrator import parse_acceptance_criteria, parse_frontmatter

    now = now or dt.datetime.now(dt.timezone.utc)
    lay = Layout(repo)
    v7 = lay.features / slug
    req = v7 / "requirements.md"
    if not req.exists():
        raise ChangeError(f"no v7 feature '{slug}' ({lay.rel(req)} not found)")
    if not osm.valid_id(slug):
        raise ChangeError(f"'{slug}' is not a valid change id (lowercase letters, digits, hyphens)")
    dest = Path(repo) / osm.CHANGES_DIR / slug
    if dest.exists():
        raise ChangeError(f"{dest.relative_to(repo)} exists already")
    prog = v7 / "implementation-progress.json"
    if prog.exists() and not force:
        raise ChangeError(f"'{slug}' already has a run ({lay.rel(prog)}): finish it as a v7 feature (0.5 still runs "
                          "it), or pass --force to migrate anyway (the run's checkpoint stays in the v7 folder)")
    text = req.read_text(encoding="utf-8")
    fm = parse_frontmatter(text)
    crit, untagged = parse_acceptance_criteria(text, cfg["preflight"]["criterion_tag_regex"])
    sec = _sections(text)
    tm = re.search(r"^#\s+(?:Requirement:\s*)?(.+)$", text, re.MULTILINE)
    title = tm.group(1).strip() if tm else slug.replace("-", " ")
    tagm = re.search(r"^\s*[-*]?\s*\**Tags\**\s*:\s*(.+)$", text, re.MULTILINE | re.IGNORECASE)
    tags = [t.strip().strip("`*_") for t in re.split(r"[,\s]+", tagm.group(1))] if tagm else []
    tags = [t for t in tags if re.fullmatch(r"[a-z0-9-]+", t)]
    domain = tags[0] if tags else re.sub(r"[^a-z0-9-]", "-", slug)
    risk = str(fm.get("risk") or "").lower()
    why = _pick(sec, "problem", "context", "why", "background") or f"Migrated from {lay.rel(req)}."
    scope = _pick(sec, "scope", "what")
    impact = _pick(sec, "impact")
    assumptions = _pick(sec, "assumption")

    (dest / "specs" / domain).mkdir(parents=True)
    (dest / ".openspec.yaml").write_text(f"schema: {osm.SCHEMA_NAME}\ncreated: {now.date().isoformat()}\n", encoding="utf-8")
    P = [f"# Proposal: {title}", "", "## Why", "", why, "", "## What Changes", "",
         scope or "\n".join(f"- {c['text']}" for c in crit) or "- (describe the change)", "",
         "## Capabilities", "", "### New Capabilities", f"- `{domain}`: {title}", "", "### Modified Capabilities", "",
         "## Impact", "", impact or "- (fill in: affected modules, contracts at risk, invariants)", "",
         "## Risk", "", (f"{risk} — " if risk in osm.TIERS else "low — ")
         + "(migrated: say in one sentence what the tests would not catch)", ""]
    if tags:
        P += [f"Tags: {', '.join(tags)}", ""]
    if fm.get("type") and fm.get("type") != "feat":
        P += [f"Type: {fm['type']}", ""]
    (dest / "proposal.md").write_text("\n".join(P), encoding="utf-8")
    S = ["# Spec Delta", "", "## Purpose", "", f"{title} — migrated from a semiPilot v7 requirements file.", "",
         "## ADDED Requirements", "", f"### Requirement: {title}",
         f"The system SHALL {title[:1].lower() + title[1:]} as the scenarios below describe.", ""]
    for c in crit:
        S += [f"#### Scenario: {_scenario_name(c['text'])} [check: {c['ref']}]",
              f"- **WHEN** the behaviour is exercised", f"- **THEN** {c['text']}", ""]
    for u in untagged:
        S += [f"#### Scenario: {_scenario_name(u)}", "- **WHEN** the behaviour is exercised", f"- **THEN** {u}", ""]
    (dest / "specs" / domain / "spec.md").write_text("\n".join(S), encoding="utf-8")
    D = ["# Design", "", "## Context", "", f"Migrated from `{lay.rel(req)}`.", ""]
    if assumptions:
        D += ["## Decisions", "", assumptions, ""]
    (dest / "design.md").write_text("\n".join(D), encoding="utf-8")
    T = ["# Tasks", "", "## 1. Implementation", ""]
    T += [f"- [ ] 1.{i} Deliver: {c['text']} — verify `{c['ref']}` passes" for i, c in enumerate(crit, 1)] or \
         ["- [ ] 1.1 Implement the change and verify every scenario's check passes"]
    (dest / "tasks.md").write_text("\n".join(T) + "\n", encoding="utf-8")
    if (v7 / "issue.md").exists():
        shutil.copy2(v7 / "issue.md", dest / "issue.md")
    if (v7 / "open-questions.md").exists():
        (dest / osm.SP_SUBDIR).mkdir(exist_ok=True)
        shutil.copy2(v7 / "open-questions.md", dest / osm.SP_SUBDIR / "open-questions.md")
    return dest
