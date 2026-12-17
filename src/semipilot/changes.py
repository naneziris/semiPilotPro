"""OpenSpec change lifecycle commands: `semipilot spec approve`, `semipilot verify`, `semipilot archive`,
`semipilot migrate`.

    /openspec-propose ─▶ /semipilot-spec-critic ─▶ semipilot spec approve ─▶ semipilot run ─▶ review ─▶ mr ─▶ merge
                                                   (hash-pinned approval)                                    │
                                                                       semipilot archive ◀────────────────────┘
                                                                       (openspec archive + an eval task)

A change whose proposal says `Delivery: interactive` is built in an agent chat (or by hand) instead of the loop,
then proven with `semipilot verify` (every check ref has a test, the checks pass, protect finds nothing, the risk
tier allows it) before `semipilot archive` accepts it.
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


# ----------------------------------------------------------------------------- verify (interactive delivery)
def _base_branch(repo: Path) -> str:
    """The branch interactive work is compared against: origin's default branch, else main, else master."""
    head = _git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    if head:
        return head.split("/", 1)[-1]
    for b in ("main", "master"):
        if _git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{b}"):
            return b
    return "main"


def _test_files(repo: Path, cfg: dict) -> list[str]:
    """Committed files that are tests by `tests.patterns` (the same matching as the loop's test lock)."""
    from .orchestrator import TestLock
    lock = TestLock(Path(repo), (cfg.get("tests") or {}).get("patterns") or [])
    return [f for f in _git(repo, "ls-files", "--", ".").splitlines() if lock.matches(f)]


def ref_tests(repo: Path, cfg: dict, refs: list[str]) -> dict:
    """check ref → the test files that name it (the same rule as the loop's red check: a ref is covered by a check
    of that name, or by a test file whose text contains it)."""
    names = {str(c.get("name")) for c in cfg.get("checks") or []}
    texts = {}
    for f in _test_files(repo, cfg):
        try:
            texts[f] = (Path(repo) / f).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            pass
    out = {}
    for r in refs:
        out[r] = ["(check: " + r + ")"] if r in names else sorted(f for f, t in texts.items() if r in t)
    return out


def verify(repo: Path, cfg: dict, change_id: str, base: Optional[str] = None, declare: bool = False,
           reason: str = "", by: Optional[str] = None, now: Optional[dt.datetime] = None, log=print) -> dict:
    """Prove a change that was built without the loop. Refuses unless every gate holds, then writes
    semipilot/verification.json. Gates, in order: the approval still holds; the change is declared interactive (or
    `declare`, recorded as declared after the build); the tree is clean; there is a diff against the base; the
    effective risk tier (declared, raised by sensitive paths in the diff) allows interactive delivery; every check
    ref names an existing test; protect finds nothing in the diff; every configured check passes.
    What it cannot prove, and the loop does: tests written and locked before the code, red before green, scope per
    task. The record says what was checked, so a reviewer can tell the two kinds of evidence apart."""
    from . import guard, risk as risk_mod
    from .orchestrator import Git, run_checks

    now = now or dt.datetime.now(dt.timezone.utc)
    c = osm.find(repo, change_id, archived_ok=False)
    if not c:
        raise ChangeError(f"no active OpenSpec change '{change_id}'")
    if not c.uses_semipilot():
        raise ChangeError(f"'{change_id}' is a plain OpenSpec change (schema {c.schema() or 'spec-driven'}): "
                          "semiPilot has nothing to verify against")
    probs = c.approval_problems()
    if probs:
        raise ChangeError(probs[0])
    cp = run_checkpoint(c)
    if cp and not str(cp.get("run_id", "")).startswith("preflight-"):
        raise ChangeError(f"'{change_id}' was built by `semipilot run` (stop reason: {cp.get('stop_reason') or 'none'}): "
                          f"its evidence is the run's report — `semipilot review {change_id}`")
    mode, declared_reason = c.delivery()
    tier, _ = c.risk()
    late = False
    if mode != "interactive":
        if not declare:
            raise ChangeError(f"'{change_id}' declares Delivery: {mode} — build it with `semipilot go {change_id}`. "
                              "If it was already built in a chat, pass --interactive: the record then says the "
                              "delivery mode was declared after the build")
        late = True
        if tier == "high":
            raise ChangeError("interactive delivery is not allowed for a high-risk change — roll the work back and "
                              f"build it with `semipilot go {change_id}`")
        if tier == "medium" and not reason:
            raise ChangeError("a medium-risk change built interactively needs --reason \"<why the loop was not worth it>\"")
    git = Git(repo)
    sp_rel = c.rel(c.sp_dir) + "/"
    dirty = [f for f in git.status_paths() if not f.startswith(sp_rel)]
    if dirty:
        raise ChangeError("commit your work first — verification is pinned to a commit, and these are uncommitted: "
                          + ", ".join(dirty[:8]) + (" …" if len(dirty) > 8 else ""))
    base_branch = _base_branch(repo)
    base_ref = base or _git(repo, "merge-base", "HEAD", base_branch)
    if not base_ref:
        raise ChangeError(f"no merge base with '{base_branch}': pass --base <commit or branch>")
    base_sha = _git(repo, "rev-parse", base_ref) or base_ref
    head = git.head()
    changed = [f for f in git.changed_files(base_sha) if not f.startswith(sp_rel)]
    if not changed or head == base_sha:
        raise ChangeError(f"nothing to verify: HEAD has no changes against {base or base_branch} — run it on the "
                          "branch with the work, before the merge (or pass --base)")
    code = [f for f in changed if not f.startswith(osm.OPENSPEC_DIR + "/")]
    assessed = risk_mod.assess({"risk": tier or ""}, cfg, code)
    if assessed["effective"] == "high":
        by_paths = f" (raised by {', '.join(assessed['escalated_by'][:5])})" if assessed["escalated_by"] else ""
        raise ChangeError(f"the change is high risk{by_paths}: interactive delivery is not allowed — build it with "
                          f"`semipilot go {change_id}`")
    if assessed["effective"] == "medium" and not (reason or declared_reason):
        raise ChangeError(f"the change is medium risk (raised by {', '.join(assessed['escalated_by'][:5]) or 'its tier'}): "
                          "interactive delivery needs a reason — pass --reason \"<why the loop was not worth it>\", or "
                          f"build it with `semipilot go {change_id}`")
    regex = cfg["preflight"]["criterion_tag_regex"]
    refs = [s.ref for s in c.scenarios(regex) if s.ref]
    tests = ref_tests(repo, cfg, refs)
    missing = [r for r, fs in tests.items() if not fs]
    if missing:
        raise ChangeError("no test names the check ref(s) " + ", ".join(missing) + " — every scenario's check must "
                          "exist as a test (name the test after the ref)")
    findings = guard.scan_change(guard.from_config(cfg), changed, git.added_lines(base_sha, exclude=[sp_rel]))
    if findings:
        raise ChangeError("protect: " + guard.describe(findings))
    if not cfg.get("checks"):
        raise ChangeError("no `checks` configured in .semipilot/config.yaml")
    files = sorted({f for fs in tests.values() for f in fs if not f.startswith("(check:")})
    log(f"running {len(cfg['checks'])} check(s) at {head[:8]} …")
    ok, errors, results = run_checks(cfg, Path(repo), task_tests=files)
    if not ok:
        raise ChangeError("a check failed:\n" + errors[-3000:])
    effective_reason = reason or declared_reason
    data = {"version": 1, "change": change_id, "mode": "interactive", "declared_after_build": late,
            "verified_by": by or who(repo), "verified_at": now.isoformat(timespec="seconds"),
            "branch": git.current_branch(), "base_branch": base_branch, "base_commit": base_sha, "commit": head,
            "approval_hash": c.content_hash(),
            "risk": {"declared": tier, "effective": assessed["effective"], "escalated_by": assessed["escalated_by"]},
            "changed_files": changed, "check_refs": tests, "protect": "clean", "checks": results,
            "not_proven": ["tests written before the code (red before green)", "tests locked during the work",
                           "scope per task"]}
    if effective_reason:
        data["reason"] = effective_reason
    c.sp_dir.mkdir(parents=True, exist_ok=True)
    c.verification_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    data["path"] = c.verification_path
    return data


def _landed_without_history(repo: Path, c: "osm.Change", v: dict, covered: list) -> bool:
    """A squash or rebase merge leaves the verified commit out of the history. The work is here all the same when the
    verification record is committed in HEAD and every file it covers differs from the commit the work started from."""
    from .orchestrator import Git

    text = Git(repo).show_file("HEAD", c.rel(c.verification_path))
    try:
        if not text or json.loads(text).get("commit") != v["commit"]:
            return False
    except ValueError:
        return False
    if not covered or not v.get("base_commit"):
        return False
    here = _git(repo, "diff", "--name-only", "--relative", v["base_commit"], "HEAD", "--", *covered).splitlines()
    return set(covered) <= set(here)


def verification_problems(repo: Path, c: "osm.Change") -> tuple[list[str], list[str]]:
    """(problems, warnings) of a change's verification on the current branch. Problems: missing or unreadable; the
    change was edited after it; the verified work is not part of this branch (by history, or squashed). Warning: files the verification
    covered changed after it (on the base branch that may be someone else's merge, so it does not refuse)."""
    v = c.verification()
    if v is None:
        return [f"no {c.rel(c.verification_path)}"], []
    if v.get("invalid") or not v.get("commit"):
        return [f"{c.rel(c.verification_path)} is not a valid verification (`semipilot verify {c.id}`)"], []
    if v.get("approval_hash") != c.content_hash():
        return [f"the change was edited after `semipilot verify` — approve it again, then verify again"], []
    covered = [f for f in v.get("changed_files") or [] if not f.startswith(osm.OPENSPEC_DIR + "/")]
    r = subprocess.run(["git", "merge-base", "--is-ancestor", v["commit"], "HEAD"], cwd=repo, capture_output=True)
    if r.returncode != 0 and not _landed_without_history(repo, c, v, covered):
        return [f"the verified commit {v['commit'][:8]} is not part of this branch — merge the work first"], []
    if not _git(repo, "rev-parse", "--verify", "--quiet", v["commit"] + "^{commit}"):
        return [], [f"the verified commit {v['commit'][:8]} is not in this clone (squashed or rebased), so later "
                    "changes to its files cannot be listed"]
    later = _git(repo, "diff", "--name-only", "--relative", v["commit"], "HEAD", "--", *covered).splitlines() if covered else []
    warn = [f"changed after verification: {', '.join(later[:6])}" + (" …" if len(later) > 6 else "")] if later else []
    return [], warn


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
    if c.uses_semipilot() and not plain and c.verification() is not None:
        problems, warnings = verification_problems(repo, c)
        if problems:
            raise ChangeError(f"'{change_id}' was built interactively, but its verification does not hold: "
                              f"{problems[0]}")
        v = c.verification()
        here = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
        if v.get("branch") and here == v["branch"] and v["branch"] != v.get("base_branch"):
            raise ChangeError(f"you are on the work branch {here}: archive after the merge, on the base branch "
                              f"({v.get('base_branch') or 'main'})")
        for w in warnings:
            log(f"warning: {w} — the archive goes ahead; run `semipilot verify` again on a branch if that matters")
    elif c.uses_semipilot() and not plain:
        cp = run_checkpoint(c)
        if not cp or str(cp.get("run_id", "")).startswith("preflight-"):
            how = (f"it declares Delivery: interactive — run `semipilot verify {change_id}` on the work branch, merge, "
                   "then archive" if c.interactive() else
                   f"merge the run branch first, then archive on the base branch (built in a chat instead? "
                   f"`semipilot verify {change_id} --interactive` on the work branch)")
            raise ChangeError(f"'{change_id}' has no semipilot run and no verification on this branch: {how} — or "
                              "pass --plain to archive it without the semipilot steps.")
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


# ----------------------------------------------------------------------------- critique (0.6)
def critique(repo: Path, cfg: dict, change_id: str, log=print) -> tuple[str, str, Path]:
    """Gate 1 in a fresh, read-only agent process (role `gate-critic`): the author of a change never grades it,
    whichever chat wrote it. Returns (APPROVED | REJECTED | UNKNOWN, the verdict block, where it was saved).

    The critic gets the spec-critic skill's instructions and checklist, the `openspec validate` output (it may not
    run commands itself) and the change id. It never records an approval: that stays `semipilot spec approve` after a
    person's yes."""
    from .runner import Runner
    from .skills_pack import skill_path

    c = osm.find(repo, change_id, archived_ok=False)
    if not c:
        raise ChangeError(f"no active OpenSpec change '{change_id}' (openspec/changes/{change_id}/)")
    if not c.uses_semipilot():
        raise ChangeError(f"{change_id} uses the {c.schema() or 'spec-driven'} schema: build it with "
                          "/openspec-apply-change (semiPilot only reviews semipilot changes)")
    validated = "(openspec validate not run: `openspec.validate: false`)"
    if (cfg.get("openspec") or {}).get("validate", True) and osm.cli_available(cfg):
        ok, out = osm.validate(cfg, repo, change_id)
        validated = ("PASSED" if ok else "FAILED") + "\n" + out[-3000:]
    skill = (skill_path("semipilot-spec-critic") / "SKILL.md").read_text(encoding="utf-8")
    skill = skill.split("\n## Recording approval", 1)[0]
    checklist = skill_path("semipilot-spec-critic") / "references" / "gate1-checklist.md"
    prompt = "\n\n".join([
        "# Role: Gate 1 critic (fresh, read-only)",
        skill,
        "## Gate 1 checklist\n" + (checklist.read_text(encoding="utf-8") if checklist.exists() else ""),
        "# Your task",
        f"Review the OpenSpec change `{change_id}` in `{c.rel()}/` against the checklist above. You may read and "
        "search the repository; you cannot run commands, and you must not change any file.",
        f"`openspec validate {change_id}` was run for you:\n```\n{validated}\n```",
        "Answer with exactly one SPEC-CRITIC block (APPROVED or REJECTED) as specified under *Output*, and nothing "
        "else. Do not ask the user to approve here and never mention `semipilot spec approve` — the person who reads "
        "your verdict decides.",
    ])
    lay = Layout(repo)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    runner = Runner(cfg, lay.runs / f"critique-{change_id}-{stamp}", cwd=repo)
    try:
        runner.harness.tier = c.risk()[0] or "low"
    except Exception:  # noqa: BLE001
        pass
    log(f"Gate 1: a fresh {runner.harness.label} process reviews {change_id} (read-only)…")
    res = runner.run("gate-critic", prompt, "gate-critic")
    text = res.text.strip()
    verdict = "APPROVED" if "SPEC-CRITIC: APPROVED" in text else "REJECTED" if "SPEC-CRITIC: REJECTED" in text else "UNKNOWN"
    out = c.dir / osm.SP_SUBDIR / "critique.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"<!-- {stamp} · content hash {c.content_hash()} -->\n{text}\n", encoding="utf-8")
    return verdict, text, out
