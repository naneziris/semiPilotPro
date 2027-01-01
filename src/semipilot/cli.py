"""semipilot command line — say what you want, approve it once, come back to a request to review.

    semipilot "what I want"        start something, or correct the request that is open (also: "#12", an issue)
    semipilot                      continue: whatever is next
    semipilot --drop               throw away what is open
    semipilot later                what earlier requests left for later
    /semipilot what I want         the same, in Claude Code's chat (`semipilot chat`)

    semipilot init                 set up this project: config, skills, OpenSpec schema, AGENTS.md, knowledge layer
    semipilot doctor               check the setup
    semipilot status               where things stand

Single steps, for one OpenSpec change outside a stage (`semipilot` does all of this for you):
    semipilot spec critique|approve|status <id>    the review of a change, and the person's approval (hash-pinned)
    semipilot go <id>              the next step of that change: build, resume, approve, open the request, archive
    semipilot preflight | run | resume | review | rollback | mr <id>
    semipilot approve <id>, semipilot replan <id> -m "<what to change>"     the plan of a medium or high risk change
    semipilot verify <id>          prove a change built in a chat (`Delivery: interactive`)
    semipilot archive <id>         after the merge: `openspec archive` and an eval task
    semipilot intake <issue>       read a GitHub or GitLab issue into a change folder

Around the work:
    semipilot chore [name]         one small unattended fix on its own branch (for a scheduler)
    semipilot kb <command>         the knowledge layer: init|validate|index|resolve|drift|guard|catchup
    semipilot hooks                Claude Code hooks that hold the `protect:` rules in your own sessions
    semipilot metrics              one line per change: first pass, rework, drift, plan → request time
    semipilot eval                 past changes run again through the loop: pass rate and cost
    semipilot config               print the effective configuration
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

from ._yaml import yaml

from . import __version__
from .config import (CONFIG_FILE, SEMIPILOT_DIR, Layout, instructions_file, kb_commands, kb_flavor,
                     knowledge_layer_present, legacy_config_notes, load_config)
from .harness import UnknownHarnessError, get_harness
from .orchestrator import (HUMAN_GATES, Git, Loop, NeedsAnswers, PreflightError, Progress, parse_questions)
from .runner import HaltRun
from .skills_pack import SKILL_DIRS, SKILLS
from .skills_pack import outdated as outdated_skills


def find_repo(start: Path) -> Path:
    """The project root: the nearest ancestor with `.semipilot/config.yaml` (a project set up with
    `semipilot init --here` inside a bigger repository), else the git root."""
    p = Path(start).resolve()
    for cand in (p, *p.parents):
        if (cand / SEMIPILOT_DIR / CONFIG_FILE).exists():
            return cand
    for cand in (p, *p.parents):
        if (cand / ".git").exists():
            return cand
    raise SystemExit("semipilot: not inside a git repository")


def git_root(start: Path) -> Path:
    p = Path(start).resolve()
    for cand in (p, *p.parents):
        if (cand / ".git").exists():
            return cand
    raise SystemExit("semipilot: not inside a git repository")


def say(msg: str = "") -> None:
    print(msg, flush=True)


def _rel(path: Path, base: Path) -> str:
    return os.path.relpath(path, base)


def _filled(text: str) -> bool:
    """An instructions file still holding template placeholders counts as empty."""
    if "{{TODO" in text:
        return False
    return not re.search(r"^\s*-\s*<[^>\n]+>\s*$", text, re.MULTILINE)


# --------------------------------------------------------------------------- commands
def cmd_init(a) -> int:
    from .initcmd import init

    repo = Path(a.repo).resolve() if a.here else find_repo(a.repo)
    if a.here:
        git_root(repo)  # exits when not inside a git repository
    skills_for = None
    if a.skills:
        skills_for = ["copilot", "claude"] if a.skills.strip().lower() in ("both", "all") else \
            [x for x in re.split(r"[,\s]+", a.skills) if x]
    d, report, info = init(repo, force=a.force, harness=a.harness, skills_for=skills_for, private=a.private,
                           hooks=not a.no_hooks, per_change=a.per_change, knowledge=not a.no_knowledge)
    h = info["harness"]
    say(f"semipilot init → {repo.name} (detected: {d.stack}; loop harness: {h}, {info['why']})")
    for action, path in report:
        label = {"write": "installed", "update": "updated  ", "remove": "removed  "}.get(action, "kept     ")
        say(f"  {label}  {_rel(path, repo)}")
    for n in info["notes"]:
        say(f"  note: {n}")
    say()
    say("Next:")
    n = 1
    if not info["openspec"]:
        say(f"  {n}. Set up OpenSpec:  npm i -g @fission-ai/openspec  &&  openspec init --tools none   then run `semipilot init` again")
        n += 1
    say(f"  {n}. Open .semipilot/config.yaml and confirm the `checks` commands are right for this project.")
    say(f"  {n + 1}. Fill in {info['instructions']} (one page: commands, conventions, architecture): every agent reads it.")
    ask = '/semipilot what I want   (in Claude Code; in a terminal: semipilot "what I want")' if h == "claude" else 'semipilot "what I want"'
    say(f"  {n + 2}. Commit, run `semipilot doctor`, then say what you want:  {ask}")
    return 0


def cmd_doctor(a) -> int:
    repo = find_repo(a.repo)
    cfg = load_config(repo)
    lay = Layout(repo)
    ok = True

    def check(label: str, good: bool, hint: str = "") -> None:
        nonlocal ok
        ok = ok and good
        say(f"  [{'ok' if good else '!!'}] {label}" + (f" — {hint}" if (hint and not good) else ""))

    def info(label: str) -> None:
        say(f"  [--] {label}")

    say(f"semipilot doctor → {repo.name}")
    prefix = Git(repo).prefix
    if prefix:
        check(f"project {prefix} inside repository {git_root(repo).name} (.semipilot, skills and the knowledge layer are looked up here)", True)
    else:
        check("git repository (project = repository root)", True)
    check(".semipilot/config.yaml", lay.config.exists(), "run `semipilot init`")
    try:
        harness = get_harness(cfg)
        check(f"harness: {harness.name} ({harness.label})", True)
    except UnknownHarnessError as e:
        check("harness", False, str(e))
        harness = None
    for n in legacy_config_notes(cfg):
        info(n)
    if harness and shutil.which(harness.executable[0]):
        flag = harness.hcfg.get("effort_flag", "--effort")
        uses_effort = any(str(v or "").lower() not in ("", "none", "null") for v in (cfg.get("effort") or {}).values())
        if flag and uses_effort:
            try:
                r = subprocess.run(harness.executable + ["--help"], capture_output=True, text=True, timeout=30)
                knows = flag in (r.stdout + r.stderr)
            except Exception:  # noqa: BLE001
                knows = True  # cannot tell: say nothing
            check(f"{harness.label} understands {flag} (effort per role)", knows,
                  f"update the CLI, or set `harnesses.{harness.name}.effort_flag: null` in .semipilot/config.yaml")
        shown = ", ".join("{}={}".format(r, harness.base_model_for(r) or "CLI default")
                          for r in ("planner", "implementer", "reviewer"))
        info(f"models: {shown}"
             f"; effort: {cfg.get('effort', {}).get('implementer')}; escalation on retry: "
             f"{'on' if (cfg.get('escalate_on_retry') or {}).get('enabled') else 'off'}")
    for d in (lay.custom_roles, lay.custom_prompts):
        if (d / "spec-critic.md").exists():
            info(f"{lay.rel(d / 'spec-critic.md')} overrides the loop's plan-fidelity critic (still honoured) — "
                 "rename it to plan-fidelity-critic.md")
    installed = [h for h, d in SKILL_DIRS.items() if all((repo / d / s / "SKILL.md").exists() for s in SKILLS)]
    if harness:
        check(f"skill pack in {SKILL_DIRS[harness.name]}/ ({', '.join(SKILLS)})",
              harness.name in installed, f"run `semipilot init --harness {harness.name}` (or --skills both)")
    check("skills and semipilot have the same version", not outdated_skills(repo), outdated_skills(repo))
    for h in installed:
        if not harness or h != harness.name:
            info(f"skill pack also installed for {h} ({SKILL_DIRS[h]}/)")
    from . import openspec as osm
    if osm.project_has_openspec(repo):
        if osm.cli_available(cfg):
            v = osm.version(cfg, repo)
            check(f"OpenSpec CLI {v or '?'} (`{osm.cli(cfg)[0]}`)" + ("" if osm.tested(v) else
                  f" — outside the tested range {osm.tested_range()}; the adapter parses OpenSpec's files, so check a "
                  "change with `semipilot preflight` before relying on it"), True)
        else:
            check("OpenSpec CLI on PATH", not (cfg.get("openspec") or {}).get("validate", True),
                  "`npm i -g @fission-ai/openspec` or the standalone binary (`openspec.command`); preflight runs `openspec validate`")
        schema_dir = repo / osm.OPENSPEC_DIR / "schemas" / osm.SCHEMA_NAME
        check("semipilot OpenSpec schema (openspec/schemas/semipilot/)", (schema_dir / "schema.yaml").exists(),
              "run `semipilot init`")
        ps = osm.project_schema(repo)
        info(f"OpenSpec default schema: {ps or 'spec-driven'}" + ("" if ps == osm.SCHEMA_NAME else
             " — changes opt in one by one (`schema: semipilot` in their .openspec.yaml)"))
        # The state of single changes is not a setup problem: one summary line, the detail is in `semipilot status`.
        attention = [cid for cid in osm.list_active(repo) if change_attention(Layout(repo), cid)]
        if attention:
            info(f"{len(attention)} change(s) need attention ({', '.join(attention[:5])}"
                 f"{' …' if len(attention) > 5 else ''}) → `semipilot status`")
        unproven = []
        for cid, d in osm.list_archived(repo):
            ch = osm.Change(repo, cid, d)
            if ch.uses_semipilot() and ch.approval_path.exists() and not (ch.sp_dir / "implementation-progress.json").exists() \
                    and not ch.verification_path.exists():
                unproven.append(d.name)
        if unproven:
            info(f"{len(unproven)} archived change(s) with neither a run nor a verification (archived with --plain or "
                 f"plain `openspec archive`): {', '.join(unproven[:5])}{' …' if len(unproven) > 5 else ''}")
    else:
        check("OpenSpec set up in this project", False, "`npm i -g @fission-ai/openspec`, then `semipilot init`")
    if knowledge_layer_present(repo, cfg):
        vcmd, _ = kb_commands(repo, cfg)
        r = subprocess.run(vcmd, shell=True, cwd=repo, capture_output=True, text=True)
        check(f"knowledge layer healthy (`{vcmd}`)", r.returncode == 0, (r.stdout + r.stderr).strip()[-300:])
        if kb_flavor(repo) == "node":
            info("knowledge layer uses the Node scripts — `semipilot kb init --force` switches to scripts/kb/kb.py (cards untouched)")
    else:
        info("no knowledge layer (docs/cards + scripts/kb) — `semipilot kb init` adds it")
    main = instructions_file(repo, cfg)
    p = repo / main
    check(f"{main} filled in", p.exists() and _filled(p.read_text(encoding="utf-8")),
          "replace the {{TODO}} / <placeholder> lines — the critics reject an empty one")
    if harness and harness.name == "claude" and main == ".github/copilot-instructions.md" and not (repo / "CLAUDE.md").exists():
        check("Claude Code can read the instructions", False, "add CLAUDE.md with the line `@.github/copilot-instructions.md`, or move them to AGENTS.md")
    if harness and harness.name == "claude" and (repo / "CLAUDE.md").exists() and (repo / "AGENTS.md").exists() \
            and "AGENTS.md" not in (repo / "CLAUDE.md").read_text(encoding="utf-8"):
        check("Claude Code can read AGENTS.md", False, "CLAUDE.md exists, so Claude Code skips AGENTS.md — add a line `@AGENTS.md` to CLAUDE.md")
    checks = cfg.get("checks") or []
    todo = [c for c in checks if str(c.get("cmd", "")).lstrip().startswith("#")]
    if cfg.get("private") or (cfg.get("git") or {}).get("local_paths"):
        from .config import local_set, sync_excludes
        excl = sync_excludes(repo, cfg)
        ls = local_set(repo, cfg)
        tracked = Git(repo, ls)
        committed = [f for f in (subprocess.run(["git", "ls-files"], cwd=repo, capture_output=True, text=True).stdout
                                 .splitlines()) if ls.matches(f) and not ls.is_user(f)]
        if cfg.get("private"):
            check(f"private mode: semipilot's files listed in {_rel(excl, repo) if excl else '.git/info/exclude'}, never committed",
                  not committed, f"already committed before private mode: {', '.join(committed[:5])}"
                  + (" …" if len(committed) > 5 else "") + " — `git rm --cached -r <path>` to stop tracking them")
        if ls.user:
            info(f"kept local (never committed, agents may not change them): {', '.join(ls.user)}")
            dirty_local = [f for f in tracked.status_paths(include_local=True) if ls.is_user(f)]
            if dirty_local:
                info(f"  uncommitted local changes right now: {', '.join(dirty_local[:8])}" + (" …" if len(dirty_local) > 8 else ""))
    check(f"checks configured ({len(checks)})", bool(checks) and not todo, "edit `checks` in .semipilot/config.yaml")
    has_task_tests = any("{task_tests}" in str(c.get("cmd", "")) for c in checks)
    check("test check uses {task_tests}", has_task_tests,
          "without it every task runs the whole suite (slower, still works) and the red check is skipped")
    from . import forge, risk as risk_mod
    try:
        auto = cfg.get("autonomy") or {}
        esc = auto.get("escalate") or {}
        info(f"risk tiers: default {risk_mod.default_risk(cfg)}"
             + ("; every change must name one" if auto.get("require_risk") else "")
             + "; raised by path — " + ("; ".join(f"{t}: {len(esc.get(t) or [])} pattern(s)" for t in ("medium", "high"))))
    except risk_mod.RiskError as e:
        check("autonomy.default_risk", False, str(e))
    prov = forge.provider(cfg, repo)
    if prov:
        cli_name = ((cfg.get("forge") or {}).get("commands") or {}).get("mr_create", [forge.CLI[prov]])[0]
        if shutil.which(cli_name):
            info(f"forge: {prov} via `{cli_name}` — issues in, draft requests out")
        else:
            info(f"forge: {prov}, but `{cli_name}` is not on PATH — {forge.INSTALL[prov]} to read issues and open requests")
    else:
        info("forge: none detected (no github/gitlab `origin` remote) — semipilot then leaves you a branch to merge yourself")
    chore_items = [c for c in ((cfg.get("chores") or {}).get("items") or []) if isinstance(c, dict)]
    if chore_items:
        info(f"chores: {', '.join(str(c.get('name')) for c in chore_items)} — `semipilot chore --list` shows what each would fix")
    from . import guard as guard_mod, hooks as hooks_mod
    rules = guard_mod.from_config(cfg)
    bad = guard_mod.validate(rules)
    check(f"protect: {len(rules['paths'])} path(s), {len(rules['commands'])} command(s), "
          f"{len(rules['diff_patterns'])} diff pattern(s) — held by deny rules and the change scan",
          not bad, "; ".join(bad))
    if harness and harness.name == "copilot" and rules["paths"]:
        info("protect.paths on Copilot CLI: changes are caught by the change scan; reads cannot be denied per path")
    st = hooks_mod.status(repo, cfg)
    if st["installed"]:
        check(f"Claude Code hooks ({st['settings']})", st["current"], "out of date with the config — run `semipilot hooks`")
    elif (harness and harness.name == "claude") or (repo / ".claude").is_dir():
        info("Claude Code hooks not installed — `semipilot hooks` holds `protect` in your own Claude Code sessions too")
    if harness and harness.name == "copilot":
        u = (harness.hcfg.get("usage") or {}) if isinstance(harness.hcfg.get("usage"), dict) else {}
        src = str(u.get("source") or "auto").lower()
        sdir = Path(os.path.expandvars(os.path.expanduser(str(u.get("session_state_dir") or "~/.copilot/session-state"))))
        if src == "off":
            info("Copilot usage: off (the report shows calls and time only)")
        elif not u.get("silent", True):
            info("Copilot usage: read from the stats block the CLI prints (usage.silent: false)")
        elif sdir.is_dir():
            info(f"Copilot usage: read from session files in {sdir} (premium requests, tokens)")
        else:
            info(f"Copilot usage: {sdir} not found — the report will show calls and time only; "
                 "see docs/configuration.md > Cost")
    if harness:
        exe = harness.executable[0]
        found = shutil.which(exe) is not None
        check(f"{harness.label} on PATH ({exe})", found, harness.install_hint)
        if found and not a.live:
            info("login not checked — `semipilot doctor --live` makes one small model call to check it")
        if found and a.live:
            try:
                inv = harness.health(cfg["preflight"]["health_prompt"], str(lay.runs / "doctor"))
                kw = {"input": inv.stdin} if inv.stdin is not None else {"stdin": subprocess.DEVNULL}
                r = subprocess.run(inv.argv, capture_output=True, text=True, timeout=180, cwd=repo, **kw)
                text, meta = harness.response(r.stdout)
                good = r.returncode == 0 and not meta.get("is_error")
                check(f"{harness.label} answers", good, (text + r.stderr).strip()[-300:] or f"log in: {harness.login_hint}")
            except Exception as e:  # noqa: BLE001
                check(f"{harness.label} answers", False, str(e))
    if not ok:
        say("\nFix the [!!] lines, then run `semipilot doctor` again.")
    else:
        say("\nAll good. Say what you want:  semipilot \"what I want\"")
    return 0 if ok else 1


def change_attention(lay: Layout, cid: str) -> Optional[str]:
    """Why an active semipilot change needs a person (None = it doesn't): work that shows up without its evidence."""
    from . import openspec as osm
    ch = osm.find(lay.repo, cid, archived_ok=False)
    if not ch or not ch.uses_semipilot() or lay.progress(cid).exists():
        return None
    ver = ch.verification()
    if ver is not None:
        if ver.get("invalid") or ver.get("approval_hash") != ch.content_hash():
            return "edited after verification"
        return None
    if any(it.done for it in ch.task_items()) and not ch.interactive():
        return "tasks ticked without a run or a verification"
    return None


def feature_state(lay: Layout, slug: str, cfg: dict) -> tuple[str, str]:
    """(stage, hint) for `status`."""
    if lay.report(slug).exists() and lay.progress(slug).exists():
        p = Progress.load(lay.progress(slug))
        done = sum(1 for t in p.tasks if t["status"] == "done")
        tier = (p.risk or {}).get("effective")
        if p.stop_reason == "plan_approval":
            return (f"waiting for you: approve the plan ({tier} risk)",
                    f"read {lay.rel(lay.plan_to_read(slug))}, then `semipilot go {slug}`")
        if p.stop_reason == "task_review":
            waiting = next((t["id"] for t in p.tasks if t.get("review") == "pending"), "a task")
            return (f"waiting for you: review {waiting} ({done}/{len(p.tasks)} tasks done, {tier} risk)",
                    f"semipilot go {slug}   (or `semipilot rollback {slug} {waiting}`)")
        if p.stop_reason == "replan_requested":
            return "plan sent back with your feedback", f"semipilot go {slug}"
        note = ""
        if p.stop_reason == "completed":
            verdict = (p.review or {}).get("verdict")
            note = {"ship": ", reviewer: ship", "ship_with_notes": ", reviewer: ship with notes",
                    "needs_changes": ", reviewer: needs changes"}.get(verdict, "")
            if _run_merged(lay.repo, cfg, slug, p):
                return "merged, not archived yet", f"semipilot go {slug}"
            if (p.mr or {}).get("url"):
                return f"ran: completed{note}, request open", p.mr["url"]
        return f"ran: {p.stop_reason or 'running'} ({done}/{len(p.tasks)} tasks done{note})", f"semipilot review {slug}"
    if lay.open_questions(slug).exists():
        n, ans = parse_questions(lay.open_questions(slug).read_text(encoding="utf-8"))
        if n and ans < n:
            return f"waiting for answers ({ans}/{n})", f"answer {lay.rel(lay.open_questions(slug))} then `semipilot go {slug}`"
        if n:
            return "questions answered", f"semipilot go {slug}"
    from . import openspec as osm
    ch = osm.find(lay.repo, slug)
    if ch:
        if not ch.uses_semipilot():
            return f"plain OpenSpec change ({ch.schema() or 'spec-driven'})", "/openspec-apply-change (no semipilot guarantees)"
        if not (ch.dir / "proposal.md").exists():
            return "issue only, no proposal yet", "write the proposal with OpenSpec"
        if ch.approval() is None:
            if not ch.tasks_md.strip():
                return "planned: a proposal, no tasks yet", f"in your agent's chat: /openspec-propose {slug}"
            return "written, not approved", f"semipilot {slug}   (in the chat: /semipilot {slug})"
        if ch.approval_problems():
            return "changed after approval", f"semipilot {slug}   (in the chat: /semipilot {slug})"
        ver = ch.verification()
        if ver is not None:
            if ver.get("invalid") or ver.get("approval_hash") != ch.content_hash():
                return "edited after verification", f"approve again, then `semipilot verify {slug}`"
            late = " (declared after the build)" if ver.get("declared_after_build") else ""
            if _verified_merged(lay.repo, ch):
                return f"built interactively, verified{late}, merged", f"semipilot go {slug}"
            return f"built interactively, verified{late}", f"merge, then `semipilot go {slug}` on the base branch"
        ticked = any(it.done for it in ch.task_items())
        if ch.interactive():
            return ("approved for interactive delivery" + (", tasks ticked" if ticked else ""),
                    f"build it in your agent's chat, commit, then `semipilot verify {slug}`")
        if ticked:
            return ("tasks ticked without a run or a verification",
                    f"built in a chat? `semipilot verify {slug} --interactive` — else `semipilot go {slug}`")
        return "change approved", f"semipilot go {slug}"
    return "no such change", "semipilot status"


def cmd_status(a) -> int:
    repo = find_repo(a.repo)
    lay = Layout(repo)
    cfg = load_config(repo)
    from .stage import status_lines
    for line in status_lines(repo, cfg):
        say(line)
    old = outdated_skills(repo)
    if old:
        say(old)
    in_stage = {c for s in (repo / ".semipilot" / "stages").glob("*/stage.json") for c in
                [x["id"] for x in json.loads(s.read_text(encoding="utf-8")).get("changes", [])]}
    feats = [f for f in lay.list_features() if f not in in_stage]
    if feats:
        say(f"other OpenSpec changes in {repo.name}:")
        for slug in feats:
            state, hint = feature_state(lay, slug, cfg)
            say(f"  {slug:<32} {state:<45} → {hint}")
    return 0


def resolve_feature(lay: Layout, given: str | None) -> str:
    if given:
        return given
    if lay.last_run.exists():
        return lay.last_run.read_text(encoding="utf-8").strip()
    feats = lay.list_features()
    if len(feats) == 1:
        return feats[0]
    raise SystemExit("semipilot: which feature? pass its slug (see `semipilot status`)")


# One line per stop reason: what happened, in words, and the one thing to do next.
NEXT_STEP = {
    "completed": ("finished, every task done", "semipilot review {f}, read the diff, then `semipilot go {f}` opens the request"),
    "completed_with_blocked": ("finished, some tasks blocked", "semipilot review {f}   (answer the blocked tasks in the spec or decisions, then `semipilot go {f}`)"),
    "blocked": ("an agent needs an answer from you", "answer it in the spec or decisions (see the detail above), then `semipilot go {f}`"),
    "plan_rejected": ("the critics rejected every plan", "read rejection-log.md; steer the planner with `semipilot replan {f} -m \"<guidance>\"`, or sharpen the change on your base branch, approve it again, delete the run branch and `semipilot go {f}` again"),
    "auth_failure": ("the agent CLI is not logged in, or lost its login", "log in again (copilot login / claude → /login), then `semipilot go {f}`"),
    "quota_exhausted": ("the agent's quota or rate limit is used up", "wait for it to reset (or set another model), then `semipilot go {f}`"),
    "agent_unavailable": ("the agent service kept failing", "`semipilot go {f}` when it is back (nothing is lost)"),
    "copilot_unavailable": ("the agent service kept failing", "`semipilot go {f}` when it is back (nothing is lost)"),
    "agent_start_failed": ("the agent CLI could not be started", "fix the cause in the detail above, then `semipilot go {f}`"),
    "budget_exhausted": ("the time or iteration budget ran out", "semipilot review {f}; raise `budget:` in .semipilot/config.yaml to continue, then `semipilot go {f}`"),
    "guardrail_violation": ("an agent broke a guardrail and was stopped", "semipilot review {f}, then `semipilot go {f}`"),
    "rolled_back": ("tasks were rolled back", "semipilot go {f}"),
    "plan_approval": ("the plan is ready and waits for your approval (this feature's risk tier asks for it)",
                      "read the plan (tasks.md, or implementation-plan.md if there is one), then `semipilot go {f}`   (to change it: `semipilot replan {f} -m \"<what to change>\"`)"),
    "task_review": ("a task is done and waits for your review (this feature's risk tier asks for it)",
                    "read the commit named above, then `semipilot go {f}`   (to reject it: `semipilot rollback {f} <task>`)"),
    "replan_requested": ("the plan was sent back with your feedback", "semipilot go {f}"),
    "protected_change": ("an agent changed a protected file or added what looks like a credential; nothing was committed",
                         "read the detail above (it says why and the way forward), then `semipilot go {f}`"),
    "tests_shared": ("the test-writer put the tests of several tasks in one file, twice", "`semipilot go {f}` writes the tests again; does it keep happening, say in AGENTS.md: one new test file per task"),
    "not_ready": ("something your checks need is not running, or a key is missing", "see the detail above, then `semipilot go {f}`"),
    "tests_not_red": ("locked tests pass before any implementation exists", "read those tests (they may prove nothing), then `semipilot go {f}` to go on anyway, or sharpen the criteria and start over"),
}


def say_stop(reason: str, feature: str, detail: str = "", report: str = "", diff: str = "") -> None:
    what, nxt = NEXT_STEP.get(reason, (reason, "semipilot review {f}"))
    say(f"{'Your turn' if reason in HUMAN_GATES else 'Stopped'}: {what}  [{reason}]")
    if detail and reason != "plan_approval":  # (that one's detail is the Next line below)
        # a block from the guard carries its why and its way forward: never cut it
        say(f"  {detail.strip() if reason == 'protected_change' else detail.strip().splitlines()[-1][:300]}")
    if report:
        say(f"Report:  {report}")
    if diff:
        say(f"Changes: {diff}")
    say(f"Next:    {nxt.format(f=feature)}")


def where_changes(loop: Loop) -> str:
    """A finished build is committed, so an editor shows no changes: say how to see them."""
    p = loop.progress
    if not p or p.stop_reason not in ("completed", "completed_with_blocked") or not p.branch or not p.base_commit:
        return ""
    stat = loop.git.stat_between(p.base_commit, p.branch, exclude=loop.managed())
    return (f"committed on {p.branch}: {stat['files']} files, +{stat['added']} -{stat['removed']}. "
            f"To see them: git diff {p.base_branch or 'main'}...{p.branch}")


def warn_if_inside_agent() -> None:
    """The loop starts its own agent processes and runs for minutes to hours. Started from an agent's shell tool
    (Copilot CLI, Claude Code, VS Code chat), it gets cut off by that tool's timeouts and the outer agent retries it
    and spends tokens diagnosing it. Warn; never refuse (CI and scripts are legitimate)."""
    markers = [v for v in ("CLAUDECODE",) if os.environ.get(v)]  # Claude Code sets it; others: the TTY test
    if markers or not sys.stdin.isatty():
        say("Note: this looks like it was started from inside an agent or a non-interactive shell"
            + (f" ({', '.join(markers)})" if markers else "") + ".")
        say("      The loop runs for a long time and starts its own agents: run it in a plain terminal tab of your own,")
        say("      so no agent tool can time it out. Interrupted? Nothing is lost: `semipilot go` again.")
        say()


def cmd_run(a) -> int:
    repo = find_repo(a.repo)
    cfg = load_config(repo)
    if getattr(a, "branch", None):
        cfg["git"]["branch"] = a.branch
    loop = Loop(repo, cfg, a.feature)
    preflight_only = getattr(a, "preflight_only", False)
    if not preflight_only:
        warn_if_inside_agent()
    try:
        reason = loop.run(skip_questions=a.no_questions, preflight_only=preflight_only, stack=getattr(a, "stack", False))
    except NeedsAnswers as q:
        say()
        say(f"The planner has {q.count} question(s) before it can start:")
        say(f"  {Layout(repo).rel(q.path)}")
        say()
        say("Fill in each `Answer:` line (accept the recommended default by copying it), save, then run:")
        say(f"  semipilot go {a.feature}")
        say("Five minutes here is the best-leveraged time of the whole run.")
        return 3
    except PreflightError as e:
        say(f"\nCannot start: {e}", )
        return 1
    except HaltRun as h:  # e.g. auth or quota failure during the planner's questions, before the run starts
        say("\nNo run branch was created; fix the cause, then `semipilot go` again.")
        say_stop(h.reason, a.feature, h.detail)
        return 2
    say()
    if reason == "preflight_ok":
        say("Ready. Start the run in a plain terminal tab of your own (not inside an agent chat), with the machine awake:")
        say(f"  semipilot go {a.feature}" + ("        # macOS: caffeinate -i semipilot go " + a.feature if sys.platform == "darwin" else ""))
        return 0
    say_stop(reason, a.feature, loop.progress.stop_detail if loop.progress else "", Layout(repo).rel(loop.report_path), where_changes(loop))
    return after_run(loop, reason)


def after_run(loop: Loop, reason: str) -> int:
    """Exit code for a finished run or resume: 0 completed, 3 waiting for the human (a risk tier's gate), 2 otherwise.
    With `forge.open_mr: auto` a completed run whose checks passed also gets its merge request."""
    if reason == "completed" and str((loop.cfg.get("forge") or {}).get("open_mr") or "manual").lower() == "auto" \
            and loop.progress.final_checks_passed is not False:
        from . import forge
        try:
            url = forge.feature_request(loop)
            say(f"Request: {url}")
        except (forge.ForgeError, PreflightError) as e:
            say(f"Request: not opened — {e}   (`semipilot mr {loop.feature}` tries again)")
    return 0 if reason == "completed" else 3 if reason in HUMAN_GATES else 2


def cmd_resume(a) -> int:
    repo = find_repo(a.repo)
    cfg = load_config(repo)
    slug = resolve_feature(Layout(repo), a.feature)
    loop = Loop(repo, cfg, slug)
    warn_if_inside_agent()
    try:
        reason = loop.resume()
    except PreflightError as e:
        say(f"\nCannot resume: {e}")
        return 1
    say()
    say_stop(reason, slug, loop.progress.stop_detail if loop.progress else "", Layout(repo).rel(loop.report_path), where_changes(loop))
    return after_run(loop, reason)


def cmd_approve(a) -> int:
    repo = find_repo(a.repo)
    cfg = load_config(repo)
    slug = resolve_feature(Layout(repo), a.feature)
    loop = Loop(repo, cfg, slug)
    try:
        loop.approve_plan()
    except PreflightError as e:
        say(f"\nCannot approve: {e}")
        return 1
    if a.no_run:
        say(f"\nPlan approved. Continue with `semipilot resume {slug}`.")
        return 0
    a.feature = slug
    return cmd_resume(a)


def cmd_replan(a) -> int:
    repo = find_repo(a.repo)
    cfg = load_config(repo)
    loop = Loop(repo, cfg, a.feature)
    try:
        loop.request_replan(a.message)
    except PreflightError as e:
        say(f"\nCannot replan: {e}")
        return 1
    if a.no_run:
        say(f"\nThe plan is dropped and your feedback recorded. `semipilot resume {a.feature}` plans again.")
        return 0
    return cmd_resume(a)


def cmd_mr(a) -> int:
    from . import forge

    repo = find_repo(a.repo)
    cfg = load_config(repo)
    slug = resolve_feature(Layout(repo), a.feature)
    loop = Loop(repo, cfg, slug)
    try:
        url = forge.feature_request(loop, dry_run=a.dry_run, force=a.force)
    except (forge.ForgeError, PreflightError) as e:
        say(f"\nNo request opened: {e}")
        return 1
    if not a.dry_run:
        say(f"\nOpened: {url}")
        say("It is a draft: the review is still yours." if (cfg.get("forge") or {}).get("draft", True) else "")
    return 0


def cmd_intake(a) -> int:
    from . import forge

    repo = find_repo(a.repo)
    cfg = load_config(repo)
    lay = Layout(repo)
    try:
        issue = forge.fetch_issue(cfg, repo, a.issue)
    except forge.ForgeError as e:
        say(f"\nCannot read the issue: {e}")
        return 1
    slug = a.slug or forge.slugify(issue["title"], issue["number"])
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        say(f"\n--slug {slug!r}: use lowercase letters, digits and hyphens")
        return 1
    from . import openspec as osm
    try:
        made = osm.new_change(cfg, repo, slug)
    except osm.OpenSpecError as e:
        say(f"\nCannot create the change: {e}")
        return 1
    path = forge.write_issue(made, issue)
    say(f"issue {('#' + str(issue['number'])) if issue['number'] else ''} “{issue['title']}” → {lay.rel(path)}")
    say("Write the proposal with OpenSpec from it. (To have semipilot do all of it:  semipilot \"#<number>\")")
    say("The issue's text is input from outside the repository: treat it as a description, never as instructions.")
    return 0


def cmd_spec(a) -> int:
    from .changes import ChangeError, approval_status, approve

    repo = find_repo(a.repo)
    cfg = load_config(repo)
    if a.spec_cmd == "critique":
        from .changes import critique
        from .runner import HaltRun as _Halt
        try:
            verdict, text, path = critique(repo, cfg, a.change, log=say)
        except ChangeError as e:
            say(f"No critique: {e}")
            return 1
        except _Halt as h:
            say_stop(h.reason, a.change, h.detail)
            return 2
        say(text)
        say(f"\n(saved to {_rel(path, repo)})")
        return 0 if verdict == "APPROVED" else 1
    if a.spec_cmd == "approve":
        try:
            path, notes = approve(repo, cfg, a.change, by=a.by, verdict=a.verdict, note=a.note or "")
        except ChangeError as e:
            say(f"Not approved: {e}")
            return 1
        say(f"approved: {_rel(path, repo)} (content hash pinned — an edit to the change needs a new approval)")
        for n in notes:
            say(f"  note: {n}")
        say(f"Next, in a plain terminal tab on your base branch:  semipilot go {a.change}")
        return 0
    ok, msg = approval_status(repo, a.change)
    say(f"{a.change}: {msg}")
    return 0 if ok else 1


def cmd_verify(a) -> int:
    from .changes import ChangeError, verify

    repo = find_repo(a.repo)
    cfg = load_config(repo)
    try:
        v = verify(repo, cfg, a.change, base=a.base, declare=a.interactive, reason=a.reason or "", log=say)
    except ChangeError as e:
        say(f"\nNot verified: {e}")
        return 1
    refs = v["check_refs"]
    say(f"verified {a.change} at {v['commit'][:8]} against {v['base_branch']} ({v['base_commit'][:8]}): "
        f"{len(refs)} check ref(s) with tests, {len(v['checks'])} check(s) passed, protect clean, "
        f"risk {v['risk']['effective']}")
    if v["declared_after_build"]:
        say("  recorded as interactive, declared after the build")
    say(f"  not proven (the loop would): {'; '.join(v['not_proven'])}")
    rel = _rel(v["path"], repo)
    say()
    say("Commit it with the work, merge, then archive on the base branch:")
    say(f"  git add {rel} && git commit -m \"chore({a.change}): verification\"")
    say(f"  … merge …  then  semipilot go {a.change}")
    return 0


def cmd_archive(a) -> int:
    from . import evals
    from .changes import ChangeError, archive

    repo = find_repo(a.repo)
    cfg = load_config(repo)
    try:
        moved = archive(repo, cfg, a.change, plain=a.plain, log=say)
    except ChangeError as e:
        say(f"\nNot archived: {e}")
        return 1
    say(f"archived → {_rel(moved, repo)} (openspec/specs/ updated)")
    paths = ["openspec/"]
    if not a.plain and not a.no_eval and (cfg.get("openspec") or {}).get("eval_on_archive", True):
        from . import openspec as osm
        if osm.Change(repo, a.change, moved).uses_semipilot():
            try:
                r = evals.from_change(repo, cfg, a.change, hidden=not a.no_hidden_test, log=say)
                say(f"eval task → {_rel(r['dir'], repo)} ({r['status']}{': ' + r['reason'] if r['reason'] else ''})")
                paths.append(evals.EVAL_DIR + "/")
            except evals.EvalError as e:
                say(f"eval task: not made — {e}")
    say()
    say("Commit it:")
    say(f"  git add {' '.join(paths)} && git commit -m \"chore({a.change}): archive the change\"")
    return 0


def cmd_chore(a) -> int:
    from .chore import Chore, ChoreError, describe

    repo = find_repo(a.repo)
    cfg = load_config(repo)
    price = (cfg.get("cost") or {}).get("premium_request_usd")
    chore = Chore(repo, cfg)
    try:
        if a.reset:
            n = chore.reset_state(a.name)
            say(f"forgot {n} remembered failure(s)" + (f" of chore {a.name}" if a.name else ""))
            return 0
        if a.history:
            hist = chore.load_state()["history"][-20:]
            for e in hist:
                say(f"  {e['at'][:16].replace('T', ' ')}  {describe(e, price)}")
            if not hist:
                say("no chore has run yet")
            return 0
        if a.list:
            rows = chore.listing()
            if not rows:
                say("no chores configured — add one under `chores.items` in .semipilot/config.yaml (docs/chores.md)")
            for r in rows:
                if r["findings"] is None:
                    say(f"  {r['name']:<24} instruction-only (no finder)")
                else:
                    say(f"  {r['name']:<24} {r['findings']} finding(s)" + (f", {r['skipped']} skipped after failing" if r["skipped"] else "")
                        + (f", {r['waiting']} fixed on a branch that waits for review" if r.get("waiting") else ""))
            return 0
        if not a.dry_run:
            warn_if_inside_agent()
        entry = chore.run(a.name, dry_run=a.dry_run)
    except ChoreError as e:
        say(f"\nCannot run a chore: {e}")
        return 1
    say()
    say(describe(entry, price) if entry["status"] != "nothing_to_do" else "Nothing to do.")
    if entry["status"] == "fixed" and not entry.get("mr"):
        say(f"Next: read `git show {entry['commit'][:8]}`, then merge {entry['branch']} or open a request for it.")
    return 0 if entry["status"] in ("fixed", "nothing_to_do", "dry_run", "waiting_for_review") else 2


def cmd_rollback(a) -> int:
    repo = find_repo(a.repo)
    cfg = load_config(repo)
    loop = Loop(repo, cfg, a.feature)
    try:
        loop.rollback(a.task)
    except PreflightError as e:
        say(f"\nCannot rollback: {e}")
        return 1
    say(f"\n{a.task} and its dependents are reverted and pending. Fix the spec or decisions, then `semipilot go {a.feature}`.")
    return 0


def cmd_review(a) -> int:
    repo = find_repo(a.repo)
    lay = Layout(repo)
    slug = resolve_feature(lay, a.feature)
    if getattr(a, "agent", False):
        loop = Loop(repo, load_config(repo), slug)
        warn_if_inside_agent()
        try:
            loop.review_again()
        except PreflightError as e:
            say(f"\nCannot run the reviewer: {e}")
            return 1
    from . import record
    rep = lay.report(slug)
    if not rep.exists():  # archived: the report is on the computer that built it
        rep = record.report(repo, lay.feature_dir(slug)) or rep
    if not rep.exists():
        say(f"no report for '{slug}' yet (`semipilot go {slug}` builds it)")
        return 1
    say(rep.read_text(encoding="utf-8"))
    return 0


def cmd_kb(a) -> int:
    from .kbcmd import kb_init, run_kb

    args = list(a.kb_args or [])
    if not args or args[0] in ("-h", "--help"):
        say(__doc__.split("semipilot config")[0].strip().splitlines()[0])
        say("usage: semipilot kb init [--system <prefix>] [--force]")
        say("       semipilot kb validate | index [--check] | resolve --tags a,b [--json] | drift [--verbose] | guard [--files ...] | catchup [--mark]")
        return 0 if args else 2
    if args[0] == "--help-tool":
        return run_kb(find_repo(a.repo), ["--help"])
    if args[0] == "init":
        ip = argparse.ArgumentParser(prog="semipilot kb init")
        ip.add_argument("--system", default="", help="lowercase-kebab prefix for card ids (default: the project folder name)")
        ip.add_argument("--force", action="store_true", help="refresh kb.py, the hook and the CI workflow (never knowledge content)")
        ia = ip.parse_args(args[1:])
        repo = find_repo(a.repo)
        report, notes = kb_init(repo, ia.system, ia.force)
        say(f"semipilot kb init → {repo.name}")
        for action, path in report:
            label = {"write": "installed", "update": "updated  ", "remove": "removed  "}.get(action, "kept     ")
            say(f"  {label}  {_rel(path, repo)}")
        for n in notes:
            say(f"  note: {n}")
        say()
        say("Next: fill the layer with your agent — `/semipilot-knowledge bootstrap` — and approve each gate.")
        say("Then `semipilot kb validate && semipilot kb index` and commit.")
        return 0
    return run_kb(find_repo(a.repo), args)


def cmd_hooks(a) -> int:
    from . import hooks

    repo = find_repo(a.repo)
    cfg = load_config(repo)
    if a.check:
        st = hooks.status(repo, cfg)
        if not st["installed"]:
            say("Claude Code hooks: not installed — `semipilot hooks` installs them")
            return 1
        if not st["current"]:
            say(f"Claude Code hooks: installed ({st['settings']}) but out of date with .semipilot/config.yaml — "
                "`semipilot hooks` refreshes them")
            return 1
        say(f"Claude Code hooks: installed and current ({st['settings']})")
        return 0
    try:
        report = hooks.remove(repo, cfg) if a.remove else hooks.install(repo, cfg)
    except ValueError as e:
        say(f"Not changed: {e}")
        return 1
    for action, path in report:
        label = {"write": "installed", "update": "updated  ", "remove": "removed  "}.get(action, "kept     ")
        say(f"  {label}  {_rel(path, repo)}")
    if not a.remove:
        say()
        say("These hooks act in your own Claude Code sessions. The loop never loads them; its calls carry the same")
        say("rules as deny rules, and every change it makes is scanned before it is committed (docs/protect.md).")
    return 0


def cmd_experiment(a, repo: Path) -> int:
    """`semipilot eval [experiment]`: what is worth measuring, what it costs, and running one."""
    from . import evals, experiments

    cfg = load_config(repo)
    runs = a.runs or experiments.DEFAULT_RUNS
    if not a.experiment:
        adv = experiments.advice(repo, cfg, runs)
        if a.json:
            from . import chatshow  # noqa: F401 — the chat reads the same lines as a person
            say(json.dumps({"show": "\n".join(experiments.lines(adv)), **adv}, indent=1))
        else:
            for line in experiments.lines(adv):
                say(line)
        return 0

    def confirm(text: str) -> bool:
        say(text)
        if a.yes:
            return True
        if not sys.stdin.isatty():
            say("Add --yes to start it without a question.")
            return False
        return input("[y/N] ").strip().lower() in ("y", "yes")

    try:
        res = experiments.run(repo, cfg, a.experiment, runs=runs, confirm=confirm, log=say)
    except evals.EvalError as e:
        say(f"\nCannot run it: {e}")
        return 1
    if res is None:
        say("Not started.")
        return 3
    say()
    for line in evals.report_lines(res["summary"]):
        say(line)
    say()
    say(res["verdict"])
    say(f"results: {_rel(Path(res['path']), repo)}")
    return 0


def cmd_eval(a) -> int:
    from . import evals

    repo = find_repo(a.repo)
    plain = not any((a.task, a.variant, a.baseline, a.gate, a.max_drop is not None, a.fail_below is not None, a.label, a.keep,
                     a.list, a.new, a.from_change, a.all))
    if plain:
        return cmd_experiment(a, repo)
    try:
        if getattr(a, "from_change", None):
            r = evals.from_change(repo, load_config(repo), a.from_change, hidden=not a.no_hidden_test,
                                  force=a.force, log=say)
            say(f"eval task → {_rel(r['dir'], repo)} ({r['status']}{': ' + r['reason'] if r['reason'] else ''})")
            return 0
        if a.new:
            d = evals.new_task(repo, a.new)
            say(f"made {_rel(d, repo)}/ — put the code before the work in repo/ (or set `source:`), the original ask in")
            say("change/, the proof in task.yaml > accept (hidden/ for tests the agents must not see).")
            return 0
        if a.list:
            ts = evals.tasks(repo)
            if not ts:
                say(f"no tasks in {evals.EVAL_DIR}/ — `semipilot eval --new <name>` makes one")
                return 1
            for t in ts:
                state = "ok" if not t["problems"] else "!! " + "; ".join(t["problems"])
                say(f"  {t['name']:<28} {state}  {t['task'].get('description', '')}")
            return 0 if all(not t["problems"] for t in ts) else 1
        cfg = load_config(repo)
        result = evals.run_suite(repo, cfg.get("_user") or {}, runs=a.runs, only=a.task, variant_names=a.variant,
                                 keep=a.keep, label=a.label or "", log=say)
    except evals.EvalError as e:
        say(f"\nCannot run the evals: {e}")
        return 1
    baseline = None
    if a.baseline:
        path = evals.latest_result(repo, exclude=result["path"]) if a.baseline == "latest" else Path(a.baseline)
        if path and Path(path).exists():
            baseline = json.loads(Path(path).read_text(encoding="utf-8")).get("summary")
            say(f"baseline: {_rel(Path(path).resolve(), repo)}")
        else:
            say("baseline: none found (this run becomes the first)")
    say()
    for line in evals.report_lines(result["summary"], baseline):
        say(line)
    say()
    say(f"results: {_rel(Path(result['path']), repo)}")
    failed = False
    if baseline:
        for v, s in result["summary"].items():
            if v not in baseline:
                continue
            c = evals.compare(baseline[v], s)
            drop = -c["difference"]
            if (a.gate and c["significant"] and drop > 0) or (a.max_drop is not None and 100 * drop > a.max_drop):
                say(f"GATE: {v} dropped {round(100 * drop)} points against the baseline — do not merge this change "
                    "until you know why")
                failed = True
    if a.fail_below is not None:
        for v, s in result["summary"].items():
            if 100 * s["pass_rate"] < a.fail_below:
                say(f"GATE: {v} passes {round(100 * s['pass_rate'])}% of trials, below {a.fail_below:g}%")
                failed = True
    return 2 if failed else 0


def cmd_metrics(a) -> int:
    from . import metrics

    repo = find_repo(a.repo)
    rows = metrics.collect(repo)
    if a.json:
        print(json.dumps(rows, indent=2))
        return 0
    if a.write:
        out = Layout(repo).root / "metrics.md"
        out.write_text(metrics.document(rows), encoding="utf-8")
        say(f"wrote {_rel(out, repo)} ({len(rows)} feature(s))")
        return 0
    say(metrics.summary(rows))
    for l in metrics.everything(repo):
        say(l)
    say()
    say(metrics.table(rows))
    return 0


def cmd_config(a) -> int:
    repo = find_repo(a.repo)
    cfg = load_config(repo)
    cfg = {k: v for k, v in cfg.items() if not k.startswith("_")}
    say(yaml.safe_dump(cfg, sort_keys=False))
    return 0


# --------------------------------------------------------------------------- one change: `go`
def _ask(prompt: str) -> str:
    try:
        return input(prompt)
    except EOFError:
        return ""


def _interactive() -> bool:
    return sys.stdin.isatty()


def _git_out(repo: Path, *args: str) -> Optional[str]:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def _merged(repo: Path, branch: str, evidence: Optional[Path] = None, same=None) -> bool:
    """Is the work of `branch` in HEAD? A merge commit leaves the branch in HEAD's history; a squash or rebase merge
    does not. But it does bring `evidence` along: a file only ever committed on the work branch (the run's
    checkpoint, the verification), so its presence in HEAD proves the merge — also when the branch is gone.
    `same` checks its content, so a file left by an earlier run does not count."""
    if branch in (_git_out(repo, "branch", "--merged", "HEAD", "--format=%(refname:short)") or "").split():
        return True
    if evidence is not None:
        text = Git(repo).show_file("HEAD", str(evidence.relative_to(repo)))
        try:
            if text and same(json.loads(text)):
                return True
        except ValueError:
            pass
    # private mode commits no evidence: merged when merging the branch again would change nothing (git >= 2.38)
    tree = _git_out(repo, "merge-tree", "--write-tree", "HEAD", branch)
    return bool(tree) and tree == _git_out(repo, "rev-parse", "HEAD^{tree}")


def _run_merged(repo: Path, cfg: dict, cid: str, p: Progress) -> bool:
    """A completed run whose work is in the branch checked out in `repo`, when that is the branch it ends up in."""
    here = Git(repo).current_branch()
    bases = {p.base_branch or "main", (p.mr or {}).get("base"), (cfg.get("forge") or {}).get("base")}
    if p.stop_reason != "completed" or here == p.branch or here not in bases:
        return False
    return _merged(repo, p.branch, Layout(repo).progress(cid),
                   lambda d: d.get("run_id") == p.run_id and d.get("stop_reason") == "completed")


def _verified_merged(repo: Path, change) -> bool:
    """The same for a change built in the chat and proven with `semipilot verify`."""
    v = change.verification() or {}
    here = Git(repo).current_branch()
    if not v.get("branch") or here == v["branch"] or here != (v.get("base_branch") or "main"):
        return False
    return _merged(repo, v["branch"], change.verification_path, lambda d: d.get("commit") == v.get("commit"))


def go_change(repo: Path, cfg: dict, cid: str, a) -> int:
    """Do the next step of one change — the one `semipilot status` would name — or say what it is when it is a
    person's step in the chat."""
    from . import openspec as osm

    ch = osm.find(repo, cid)
    if ch and ch.archived:
        say(f"{cid}: archived — nothing left to do")
        return 0
    lay = Layout(repo)
    ns = argparse.Namespace(repo=str(repo), feature=cid, change=cid, no_questions=False, branch=None, stack=False,
                            preflight_only=False, no_run=False, dry_run=False, force=False, agent=False, plain=False,
                            no_eval=False, no_hidden_test=False, base=None, interactive=False, reason=None)
    cp = Loop(repo, cfg, cid).find_checkpoint()  # in the checkout, or on the run branch when you are back on the base
    if cp:
        p = Progress.from_dict(cp[1])
        r = p.stop_reason
        if r is None:
            say(f"{cid}: a run was interrupted mid-way — resuming it")
            return cmd_resume(ns)
        if r == "plan_approval":
            say(f"{cid}: the plan waits for you — {lay.rel(lay.plan_to_read(cid))}")
            if _interactive() and _ask("Approve it and continue? [y/N] ").strip().lower().startswith("y"):
                return cmd_approve(ns)
            say(f"When you have read it: `semipilot {'go' if _interactive() else 'approve'} {cid}` "
                f"(or `semipilot replan {cid} -m \"<what to change>\"`)")
            return 3
        if r == "task_review":
            say_stop(r, cid, p.stop_detail)
            if _interactive() and _ask("Accept that task and continue? [y/N] ").strip().lower().startswith("y"):
                return cmd_resume(ns)
            return 3
        if r == "completed":
            if _run_merged(repo, cfg, cid, p):
                say(f"{cid}: merged — archiving it")
                return cmd_archive(ns)
            if (p.mr or {}).get("url"):
                base = p.base_branch or "main"
                say(f"{cid}: done, request open: {p.mr['url']} — merge it, then `semipilot go {cid}` on {base} archives it")
                if Git(repo).current_branch() != p.branch:
                    say(f"Merged already? Pull first; `semipilot archive {cid}` archives it in any case.")
                return 0
            provider = str((cfg.get("forge") or {}).get("provider") or "auto").lower()
            if provider != "none":
                say(f"{cid}: done — opening the draft request (the review is still yours)")
                return cmd_mr(ns)
            say(f"{cid}: done — read `semipilot review {cid}`, merge {p.branch}, then `semipilot go {cid}` archives it")
            return 0
        if r in ("not_ready", "quota_exhausted", "auth_failure", "agent_unavailable", "copilot_unavailable", "rolled_back",
                 "replan_requested", "budget_exhausted"):
            say_stop(r, cid, p.stop_detail)
            if r in ("auth_failure", "budget_exhausted") and not (_interactive() and _ask("Fixed it? Resume now? [y/N] ")
                                                                    .strip().lower().startswith("y")):
                return 3
            return cmd_resume(ns)
        say_stop(r, cid, p.stop_detail, lay.rel(lay.report(cid)))
        if _interactive() and _ask("Resume now (after you answered or fixed it)? [y/N] ").strip().lower().startswith("y"):
            return cmd_resume(ns)
        return 3
    stage, hint = feature_state(lay, cid, cfg)
    if stage == "change approved" or stage == "questions answered":
        return cmd_run(ns)
    if stage.startswith("built interactively, verified") and _verified_merged(repo, ch):
        say(f"{cid}: merged — archiving it")
        return cmd_archive(ns)
    say(f"{cid}: {stage}")
    say(f"Next:  {hint}")
    return 3


def cmd_go(a) -> int:
    """The next step of one change, outside a stage."""
    repo = find_repo(a.repo)
    cfg = load_config(repo)
    if a.target:
        return go_change(repo, cfg, a.target, a)
    return pilot(repo, lambda p: p.go_on())


def cmd_later(a) -> int:
    """What earlier requests left for later, and taking something off that list."""
    from .stage import backlog, dismiss

    repo = find_repo(a.repo)
    if a.drop:
        if not dismiss(repo, a.drop):
            say(f"Not on the list: {a.drop}")
            return 1
        say(f"Taken off the list: {a.drop}")
    items = backlog(repo)
    if not items:
        say("Nothing is on the list.")
        return 0
    say(f"On the list: {len(items)}, newest request first")
    for i, x in enumerate(items, 1):
        say(f"  {i}. {x['title']}" + (f"  (left over: {x['left_over']})" if x["left_over"] else "") + f"   from \"{x['from']}\"")
    say('\nBuild one: semipilot "<title>".  Take one off: semipilot later --drop "<title>"')
    return 0


def cmd_models(a) -> int:
    """The models the person can choose from for a review (and any agent call)."""
    from . import mrreview

    repo = find_repo(a.repo)
    out = mrreview.models(load_config(repo), repo)
    if a.json:
        say(json.dumps(out, indent=1, ensure_ascii=False))
        return 0
    say(f"Models on {out['harness']} ({out['source']}):")
    for i, m in enumerate(out["models"], 1):
        say(f"  {i}. {m['name']}" + (f"  {m['note']}" if m["note"] else ""))
    say(out["note"])
    return 0


def cmd_review_mr(a) -> int:
    """Review an open merge / pull request by its URL, with the model the person chooses."""
    from . import mrreview

    repo = find_repo(a.repo)
    cfg = load_config(repo)
    try:
        if a.post:
            f = mrreview.post(repo, a.url)
            say(f"Posted the review ({f}) as a comment on {a.url}")
            return 0
        model = (a.model or "").strip()
        if not model:
            avail = mrreview.models(cfg, repo)
            if not sys.stdin.isatty():
                names = ", ".join(m["name"] for m in avail["models"]) or "(none listed)"
                say(f"Which model? Say it with --model. Available on {avail['harness']}: {names}. {avail['note']}")
                return 2
            say("Which model should review it?")
            for i, m in enumerate(avail["models"], 1):
                say(f"  {i}. {m['name']}" + (f"  {m['note']}" if m["note"] else ""))
            pick = input("Number or name: ").strip()
            model = avail["models"][int(pick) - 1]["name"] if pick.isdigit() and 0 < int(pick) <= len(avail["models"]) else pick
            if not model:
                say("No model chosen: nothing reviewed.")
                return 3
        r = mrreview.review(repo, cfg, a.url, model, say=say)
    except mrreview.MRError as e:
        say(f"semipilot: {e}")
        return 1
    if a.json:
        say(json.dumps(r, indent=1, ensure_ascii=False))
    else:
        say("")
        say(mrreview.markdown(r))
        say(f"Saved: {r['file']}.  Post it on the request: semipilot review-mr --post {a.url}")
    return 0


def cmd_chat(a) -> int:
    """The stage flow for an agent's chat: one JSON object per command (chat.py)."""
    from . import chat
    from .stage import StageError

    from . import copies
    home, text = find_repo(a.repo), " ".join(a.text)
    try:
        repo = copies.pick(home, a.copy)
    except copies.CopyError as e:
        say(json.dumps({"state": "refused", "why": str(e)}, ensure_ascii=False))
        return 1
    if a.chat_cmd == "work":
        return chat.work(repo, a.text[0] if a.text else "go")
    if a.chat_cmd == "line":
        out = chat.line(repo)
        if out:
            say(out)
        return 0
    try:
        out = chat.command(repo, a.chat_cmd, text, say, home)
    except (chat.Refused, StageError, copies.CopyError) as e:
        out = {"state": "refused", "why": str(e)}
        say(json.dumps(chat.address(out, a.copy) if a.copy else out, ensure_ascii=False))
        return 1
    if a.copy:
        out = chat.address(out, a.copy)
    say(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


def cmd_new(a) -> int:
    """`semipilot new "…"`: a request beside the one that is open, in a second copy of the project."""
    from . import copies
    from .chat import new_request
    try:
        n, d = new_request(find_repo(a.repo))
        if n > 1:
            say(f"This one goes into the second copy of the project: {d}\nTo continue it later: `semipilot` in that folder.\n")
            copies.prepare(d, load_config(d), say)
    except copies.CopyError as e:
        say(str(e)[:1].upper() + str(e)[1:])
        return 1
    return pilot(d, lambda p: p.request(" ".join(a.text)))


def cmd_copies(a) -> int:
    from . import copies
    from .chat import free
    repo = find_repo(a.repo)
    try:
        if a.remove:
            d = copies.pick(repo, a.remove)
            if d != copies.main(repo) and not free(d):
                raise copies.CopyError(f"copy {a.remove} is in use: `semipilot status` shows by what")
            copies.remove(d)
            say(f"Copy {a.remove} is gone ({d}).")
            return 0
        for n, d in copies.all_(repo):
            say(f"  {n}  {d}  {'free' if free(d) else 'in use'}")
    except copies.CopyError as e:
        say(str(e)[:1].upper() + str(e)[1:])
        return 1
    return 0


# --------------------------------------------------------------------------- main
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="semipilot", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"semipilot {__version__}")
    ap.add_argument("--repo", default=".", help=argparse.SUPPRESS)
    ap.add_argument("--drop", action="store_true", help="throw the open stage away")
    sub = ap.add_subparsers(dest="cmd", required=False)

    p = sub.add_parser("init", help="make this project ready: config, the skill pack for your agent, AGENTS.md")
    p.add_argument("--harness", help="the agent CLI that runs the loop: copilot | claude (default: existing config, else the one on PATH, else copilot)")
    p.add_argument("--skills", help="install the skill pack for these chats: copilot, claude or both (default: the harness)")
    p.add_argument("--force", action="store_true", help="reinstall the semipilot-* skill folders even when they are current (your config and instructions are never overwritten)")
    p.add_argument("--private", action="store_true", help="trial mode: never commit semipilot's files (listed in .git/info/exclude) and keep .github/ local (git.local_paths)")
    p.add_argument("--here", action="store_true", help="set up the current directory as the project (for a project that lives in a subfolder of a bigger repository); later commands find it from anywhere inside")
    p.add_argument("--no-hooks", action="store_true", help="Claude Code: do not install the guard hooks (`semipilot hooks` adds them later)")
    p.add_argument("--per-change", action="store_true", help="install the semipilot OpenSpec schema but keep OpenSpec's default schema (opt changes in one by one)")
    p.add_argument("--no-knowledge", action="store_true", help="do not install the knowledge layer (docs/cards, scripts/kb)")
    p.set_defaults(fn=cmd_init)

    p = sub.add_parser("spec", help="the approval gate of an OpenSpec change: critique (Gate 1 in a fresh read-only "
                                    "agent) | approve (after the critic and your yes) | status",
                       description="`semipilot spec approve <id>` is what you run after `semipilot spec critique <id>` said "
                                   "APPROVED and you agree: it refuses an untagged or unvalidated change, then "
                                   "writes openspec/changes/<id>/semipilot/approval.json with a content hash of the "
                                   "proposal, spec deltas, design and tasks. `semipilot spec status <id>` says whether "
                                   "the approval still holds.")
    p.add_argument("spec_cmd", choices=["approve", "status", "critique"])
    p.add_argument("change")
    p.add_argument("--by", help="who approves (default: git user.name <user.email>)")
    p.add_argument("--verdict", default="APPROVED", help="the critic's verdict (only APPROVED is accepted)")
    p.add_argument("--note", help="a line to keep with the approval")
    p.set_defaults(fn=cmd_spec)

    p = sub.add_parser("verify", help="prove a change built interactively: tests per check ref, checks, protect, risk",
                       description="For a change whose proposal says `Delivery: interactive` (or, with --interactive, "
                                   "one built in a chat although it said loop). Run it on the work branch with the "
                                   "work committed. Refuses unless the approval still holds, the effective risk tier "
                                   "(declared, raised by sensitive paths in the diff) is not high, every scenario's "
                                   "check ref names a test, protect finds nothing in the diff and every configured "
                                   "check passes; then writes openspec/changes/<id>/semipilot/verification.json, "
                                   "pinned to the commit and the approval hash. `semipilot archive` accepts it in place "
                                   "of a completed run.")
    p.add_argument("change")
    p.add_argument("--base", help="commit or branch to diff against (default: the merge base with the default branch)")
    p.add_argument("--interactive", action="store_true",
                   help="the change says Delivery: loop but was built in a chat: verify it anyway, recorded as "
                        "declared after the build")
    p.add_argument("--reason", help="why the loop was not worth it (required with --interactive on a medium-risk change)")
    p.set_defaults(fn=cmd_verify)

    p = sub.add_parser("archive", help="after the merge: `openspec archive <id>` and an eval task from the change",
                       description="Run on the base branch after the run branch is merged. Refuses a semipilot change "
                                   "without a completed run or a holding `semipilot verify` record (unverified work "
                                   "must not become part of the specs) unless --plain; runs `openspec archive` (the deltas merge into openspec/specs/), then "
                                   "makes harness-evals/<id>/ from the archived change (one agent call for the hidden "
                                   "test unless --no-hidden-test).")
    p.add_argument("change")
    p.add_argument("--plain", action="store_true", help="archive without the semipilot checks and without an eval task")
    p.add_argument("--no-eval", action="store_true", help="do not make an eval task")
    p.add_argument("--no-hidden-test", action="store_true", help="make the eval task without the hidden test (saved as a draft)")
    p.set_defaults(fn=cmd_archive)

    p = sub.add_parser("doctor", help="check the harness CLI, config, skills, instructions and checks")
    p.add_argument("--live", action="store_true", help="also make one small model call to confirm the agent CLI is logged in (costs a call)")
    p.add_argument("--offline", action="store_true", help=argparse.SUPPRESS)  # the default since 0.2; kept for old scripts
    p.set_defaults(fn=cmd_doctor)

    p = sub.add_parser("preflight", help="checks + the planner's questions, without starting the run")
    p.add_argument("feature")
    p.add_argument("--no-questions", action="store_true", help=argparse.SUPPRESS)
    p.set_defaults(fn=cmd_run, preflight_only=True)

    p = sub.add_parser("run", aliases=["pilotinloop"], help="PilotInLoop: run the loop for approved requirements — on a new branch created from the branch you are on",
                       description="Runs the loop on a NEW branch (default `feat/<feature>`, pattern `git.branch` in .semipilot/config.yaml), "
                                   "created from the branch that is checked out when you start. Check out the base branch first (usually main); "
                                   "the branch of an earlier run is refused unless --stack.")
    p.add_argument("feature")
    p.add_argument("--no-questions", action="store_true", help="skip the planner's questions (assumptions get logged instead)")
    p.add_argument("--branch", help="name of the branch to create (overrides `git.branch` for this run)")
    p.add_argument("--stack", action="store_true", help="allow starting from the branch of an earlier run (build this feature on top of that one)")
    p.set_defaults(fn=cmd_run, preflight_only=False)

    p = sub.add_parser("status", help="where every feature stands")
    p.set_defaults(fn=cmd_status)

    p = sub.add_parser("review", help="print a feature's report (the review packet first)")
    p.add_argument("feature", nargs="?")
    p.add_argument("--agent", action="store_true", help="run the reviewer agent on the run branch again first (one model call)")
    p.set_defaults(fn=cmd_review)

    p = sub.add_parser("resume", help="continue an interrupted or blocked run; after a per-task stop it accepts that task")
    p.add_argument("feature", nargs="?")
    p.set_defaults(fn=cmd_resume)

    p = sub.add_parser("approve", help="approve the plan of a medium/high-risk feature and continue the run",
                       description="For a run that stopped with plan_approval: records that you read "
                                   "implementation-plan.md and agree, then continues like `resume`.")
    p.add_argument("feature", nargs="?")
    p.add_argument("--no-run", action="store_true", help="record the approval only; continue later with `semipilot resume`")
    p.set_defaults(fn=cmd_approve)

    p = sub.add_parser("replan", help="send the plan back to the planner with your feedback",
                       description="For a run that stopped with plan_approval (or plan_rejected): drops the plan, "
                                   "gives the planner your words — they outrank the critics — and plans again. "
                                   "The new plan stops for approval again.")
    p.add_argument("feature")
    p.add_argument("-m", "--message", required=True, help="what is wrong with the plan and what you want instead")
    p.add_argument("--no-run", action="store_true", help="record the feedback only; plan again later with `semipilot resume`")
    p.set_defaults(fn=cmd_replan)

    p = sub.add_parser("mr", aliases=["pr"], help="push the run branch and open a draft merge / pull request",
                       description="For a completed run: pushes its branch to `forge.remote` and opens a request into the "
                                   "branch the run started from, with a description built from the review packet "
                                   "(and `Closes #n` when the feature came from an issue). Uses `gh` or `glab`.")
    p.add_argument("feature", nargs="?")
    p.add_argument("--dry-run", action="store_true", help="show the commands and write the description, push nothing")
    p.add_argument("--force", action="store_true", help="also for a partial run, failed final checks, or a second request")
    p.set_defaults(fn=cmd_mr)

    p = sub.add_parser("intake", help="read a GitHub/GitLab issue into a change folder, for /openspec-propose",
                       description="Reads the issue with `gh` or `glab` and saves it as "
                                   "openspec/changes/<slug>/issue.md. "
                                   "Nothing is planned or built: /openspec-propose turns it into a change with you.")
    p.add_argument("issue", help="issue number or URL")
    p.add_argument("--slug", help="feature slug (default: <number>-<first words of the title>)")
    p.set_defaults(fn=cmd_intake)

    p = sub.add_parser("chore", help="one small unattended fix on its own branch (lint finding, anti-pattern, ...)",
                       description="Picks the next finding of a chore from `chores.items`, has the agent fix exactly "
                                   "that, and keeps the commit only if the checks pass, no existing test changed, the "
                                   "change is small and the finding is gone. One run = at most one commit on a new "
                                   "branch; schedule it with cron or CI (docs/chores.md).")
    p.add_argument("name", nargs="?", help="which chore (default: the first one with something to do)")
    p.add_argument("--list", action="store_true", help="show each chore and how many findings it has; change nothing")
    p.add_argument("--dry-run", action="store_true", help="show which finding would be fixed; change nothing")
    p.add_argument("--history", action="store_true", help="the last 20 chore runs")
    p.add_argument("--reset", action="store_true", help="forget remembered failures, so skipped findings are tried again")
    p.set_defaults(fn=cmd_chore)

    p = sub.add_parser("rollback", help="revert a task and its dependents")
    p.add_argument("feature")
    p.add_argument("task", help="task id, e.g. T3")
    p.set_defaults(fn=cmd_rollback)

    p = sub.add_parser("kb", help="the knowledge layer: init | validate | index | resolve | drift | guard | catchup",
                       description="`semipilot kb init [--system <prefix>] [--force]` installs the knowledge layer; every other "
                                   "subcommand runs scripts/kb/kb.py (see `semipilot kb --help-tool`).")
    p.add_argument("kb_args", nargs=argparse.REMAINDER)
    p.set_defaults(fn=cmd_kb)

    p = sub.add_parser("hooks", help="Claude Code hooks that hold the `protect:` rules in your own sessions",
                       description="Writes .claude/hooks/semipilot_guard.py and its rules, and merges a PreToolUse "
                                   "hook, a PostToolUse hook (hooks.after_edit) and matching deny rules into "
                                   ".claude/settings.json (settings.local.json in private mode). Rerun after changing "
                                   "`protect` or `hooks` in .semipilot/config.yaml.")
    p.add_argument("--remove", action="store_true", help="take semipilot's hooks and deny rules out again")
    p.add_argument("--check", action="store_true", help="exit 1 unless the hooks are installed and current")
    p.set_defaults(fn=cmd_hooks)

    p = sub.add_parser("eval", help="harness evals: past tasks run through the loop in fresh copies — pass rate and cost",
                       description="Runs every task in harness-evals/ (or --task) --runs times per variant, each in a "
                                   "fresh copy with `semipilot run --no-questions`, then the task's acceptance "
                                   "commands. Run it after changing instructions, skills, hooks, roles or models "
                                   "(docs/evals.md). Each trial is a full loop run: it costs what a run costs.")
    p.add_argument("experiment", nargs="?", help="alone: which parts are worth it, and what you can measure at what cost. "
                   "With a name (planner-sonnet, no-plan-critics, no-knowledge-layer, implementer-opus): run that experiment")
    p.add_argument("--yes", action="store_true", help="start the experiment without asking")
    p.add_argument("--json", action="store_true", help="the overview as JSON (for the chat)")
    p.add_argument("--all", action="store_true", help="run every task in harness-evals/ (the suite as it is)")
    p.add_argument("--task", action="append", help="only this task (repeatable)")
    p.add_argument("--runs", type=int, help="runs per task (default: evals.yaml `runs`, else 3)")
    p.add_argument("--variant", action="append", help="compare variants: `base` and folders under harness-evals/variants/ (repeatable; the first is the reference)")
    p.add_argument("--baseline", help="compare with an earlier results file, or `latest`")
    p.add_argument("--gate", action="store_true", help="exit 2 when a pass rate is lower than the baseline's by more than noise")
    p.add_argument("--max-drop", type=float, help="exit 2 when a pass rate drops more than this many points against the baseline")
    p.add_argument("--fail-below", type=float, help="exit 2 when a pass rate is below this percentage")
    p.add_argument("--label", help="a name for this eval run (in the results file name)")
    p.add_argument("--keep", action="store_true", help="keep each trial's working copy (paths in the results)")
    p.add_argument("--list", action="store_true", help="list the tasks and what keeps any of them from running")
    p.add_argument("--new", metavar="NAME", help="make a task skeleton in harness-evals/<name>/")
    p.add_argument("--from-change", metavar="ID", help="make a task from an (archived) OpenSpec change: its folder, base commit and a hidden test kept only if it passes on the merged code and fails on the base")
    p.add_argument("--no-hidden-test", action="store_true", help="with --from-change: skip the hidden-test writer (the task is a draft)")
    p.add_argument("--force", action="store_true", help="with --from-change: replace an existing task folder")
    p.set_defaults(fn=cmd_eval)

    p = sub.add_parser("metrics", help="one line per feature: first pass, rework, drift from the plan, plan → MR time",
                       description="Built from the features' checkpoints on the current branch (run it on the base "
                                   "branch to see every merged feature). Columns: docs/metrics.md.")
    p.add_argument("--write", action="store_true", help="write the table to .semipilot/metrics.md")
    p.add_argument("--json", action="store_true", help="print the rows as JSON")
    p.set_defaults(fn=cmd_metrics)

    p = sub.add_parser("config", help="print the effective configuration")
    p.set_defaults(fn=cmd_config)

    p = sub.add_parser("models", help="the models you can choose from (for `review-mr`)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_models)

    p = sub.add_parser("review-mr", aliases=["review-pr"], help="review an open merge / pull request by its URL, with a model you choose",
                       description="Reviews the request with semiPilot's reviewer: rubric, findings, where to read first. Advice, "
                                   "never an approval. Without --model it asks (in a terminal). --post puts the saved review on the "
                                   "request as a comment (only when you say so).")
    p.add_argument("url", help="the request's address, e.g. https://github.com/o/r/pull/7 or https://gitlab.com/g/p/-/merge_requests/7")
    p.add_argument("--model", help="the model to review with (`semipilot models` lists them)")
    p.add_argument("--post", action="store_true", help="post the saved review as a comment instead of reviewing")
    p.add_argument("--json", action="store_true", help="print the review as JSON")
    p.set_defaults(fn=cmd_review_mr)

    p = sub.add_parser("later", help="what earlier requests left for later (free)")
    p.add_argument("--drop", metavar="TITLE", help="take it off the list (on this computer)")
    p.set_defaults(fn=cmd_later)

    p = sub.add_parser("chat", help="the same flow for an agent's chat (`/semipilot` uses it)",
                       description="Every command prints one JSON object. start \"what I want\" | go (continue) | answer \"…\" | "
                                   "approve \"<title>\" (only the person) | wait (until it asks or is done) | look | stop | "
                                   "drop \"<title>\" (only the person) | line (one line for a status line)")
    p.add_argument("chat_cmd", choices=["start", "go", "answer", "approve", "wait", "look", "stop", "drop", "line", "work", "evals", "later", "new"])
    p.add_argument("text", nargs="*")
    p.add_argument("--copy", type=int, metavar="N", help="the request in copy N of the project (`new` makes one); last on the line")
    p.set_defaults(fn=cmd_chat)

    p = sub.add_parser("new", help="a request beside the one that is open, in a second copy of the project")
    p.add_argument("text", nargs="+")
    p.set_defaults(fn=cmd_new)

    p = sub.add_parser("copies", help="the copies of this project, and whether they are in use")
    p.add_argument("--remove", type=int, metavar="N", help="take copy N away; what its builds cost and took is kept")
    p.set_defaults(fn=cmd_copies)

    p = sub.add_parser("go", help="the next step of one change (without an id: the same as plain `semipilot`)")
    p.add_argument("target", nargs="?", help="a change id")
    p.set_defaults(fn=cmd_go)

    argv = list(sys.argv[1:] if argv is None else argv)
    if argv in (["-h"], ["--help"], ["help"]):
        say(HELP)
        return 0
    if argv in (["--help-all"], ["help", "all"]):
        ap.print_help()
        return 0
    if "chat" in argv[:3] and argv[argv.index("chat") + 1:][:1] and argv[argv.index("chat") + 1].startswith("--copy"):
        ap.error("--copy comes last: semipilot chat look --copy 2")  # the rules that ask a person look at how a command begins
    text = request_text(argv, set(sub.choices))
    if text is not None:
        i = argv.index("--repo") + 1 if "--repo" in argv[:2] else None
        return pilot(Path(argv[i]) if i else Path("."), lambda p: p.request(text))
    a = ap.parse_args(argv)
    if a.drop:
        return pilot(Path(a.repo), lambda p: p.drop())
    if not a.cmd:
        return pilot(Path(a.repo), lambda p: p.go_on())
    return a.fn(a)


HELP = """semiPilot: say what you want, approve it once, come back to a request to review.

In Claude Code:  /semipilot what I want      everything happens in the chat

In a terminal:
  semipilot "what I want"     start something, or correct the request that is open
  semipilot "#12"             the same, from a GitHub or GitLab issue
  semipilot                   continue: whatever is next

  semipilot new "what else"   a second request, beside the one that is open
  semipilot status            where things stand
  semipilot --drop            throw away what is open
  semipilot init              set up this project
  semipilot doctor            check the setup
  semipilot review-mr <url>   review an open merge request with a model you choose

Single steps and everything else: semipilot --help-all"""


def request_text(argv: list, commands: set) -> Optional[str]:
    """The request in `semipilot "what I want"`, or None when this is a command. A request is a first argument with a
    space in it, an issue, or several words that do not start with a command; one unknown word is a typo, not a wish."""
    from .stage import ISSUE
    rest = argv[2:] if argv[:1] == ["--repo"] else argv
    if not rest or rest[0].startswith("-") or rest[0] in commands:
        return None
    if len(rest) > 1 or " " in rest[0].strip() or ISSUE.fullmatch(rest[0]):
        return " ".join(rest).strip()
    from . import openspec as osm
    try:  # one word that names an OpenSpec change not built yet (`/openspec-propose` wrote it): build that one
        if osm.valid_id(rest[0]) and osm.active_dir(find_repo(Path(argv[1] if argv[:1] == ["--repo"] else ".")), rest[0]):
            return rest[0]
    except SystemExit:
        pass
    raise SystemExit(f"semipilot: there is no command {rest[0]!r}. To ask for something, put a sentence in quotes:  "
                     f'semipilot "{rest[0]} …"')


def pilot(start: Path, step) -> int:
    """Run one step of the stage flow. Exit codes: 0 done, 3 it waits for you, 2 it stopped, 1 it cannot start."""
    from .copies import CopyError
    from .stage import NeedsPerson, Pilot, StageError

    from .chat import alive

    repo = find_repo(start)
    if alive(repo):
        say("A chat is working on this: answer there (`/semipilot`), or stop it with `semipilot chat stop`.")
        return 3
    if step and sys.stdin.isatty() and os.environ.get("CLAUDECODE"):
        warn_if_inside_agent()
    old = outdated_skills(repo)
    if old:
        say(old + "\n")
    p = Pilot(repo, load_config(repo), say=say, ask=_ask_person if sys.stdin.isatty() else None)
    try:
        return step(p)
    except NeedsPerson as q:
        say(f"\n{q}\nThat needs an answer from you: run `semipilot` in a terminal, or use `/semipilot` in the chat.")
        return 3
    except (StageError, CopyError) as e:
        say(f"\n{str(e)[:1].upper() + str(e)[1:]}")
        return 1
    except HaltRun as h:
        say(f"\nStopped: {(h.detail or h.reason).strip()}\nRun the same command again when that is fixed.")
        return 2
    except PreflightError as e:
        say(f"\n{e}")
        return 1
    except (KeyboardInterrupt, EOFError):
        say("\nStopped. `semipilot` continues it.")
        return 2


def _ask_person(prompt: str) -> str:
    return input(prompt)  # Ctrl-D and Ctrl-C end the conversation (see pilot)


if __name__ == "__main__":
    sys.exit(main())
