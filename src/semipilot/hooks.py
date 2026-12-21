"""`semipilot hooks` — Claude Code hooks that hold the `protect:` rules in interactive sessions.

Writes, in the project:
    .claude/hooks/semipilot_guard.py     guard.py, standard library only — runs without semipilot installed
    .claude/hooks/semipilot-guard.json   the rules, generated from .semipilot/config.yaml (rerun after a change)
    .claude/settings.json                merged, never replaced: a PreToolUse hook (block before the tool runs), a
                                         PostToolUse hook on edits (`hooks.after_edit`: formatter / linter) and the
                                         matching `permissions.deny` rules, and the `ask` rules that keep
                                         approving a build with the person (`ASK`). In private mode: settings.local.json.

The loop does not use these: its calls load no settings files (`--setting-sources ""`), so a repository cannot
widen an agent's permissions. There the same rules hold as deny rules on every call and as the change scan after
every call (guard.py). The hooks cover what you do with Claude Code yourself.
"""
from __future__ import annotations

import json
from importlib import resources
from pathlib import Path
from typing import Optional

from . import guard
from .harness import claude_protect_rules

HOOK_DIR = ".claude/hooks"
SCRIPT = "semipilot_guard.py"
MARKER = SCRIPT  # our hook entries are the ones whose command runs this script
PRE_MATCHER = "Read|Edit|Write|MultiEdit|NotebookEdit|Grep|Bash"
POST_MATCHER = "Edit|Write|MultiEdit|NotebookEdit"


# Claude Code rules for semiPilot itself. `ask` comes before `allow` and prompts in every permission mode, auto mode too:
# what only a person may decide. The rest of `semipilot chat` runs without a prompt, or a conversation is not one.
ASK = ["Bash(semipilot chat approve *)", "Bash(semipilot chat drop *)", "Bash(semipilot --drop *)", "Bash(semipilot spec approve *)",
       "Bash(semipilot approve *)", "Bash(semipilot eval *)", "Bash(semipilot review-mr --post *)"]
ALLOW = ["Bash(semipilot chat *)", "Bash(semipilot status *)", "Bash(semipilot models)", "Bash(semipilot models *)"]


def settings_path(repo: Path, private: bool) -> Path:
    return Path(repo) / ".claude" / ("settings.local.json" if private else "settings.json")


def hook_command(mode: str) -> str:
    return f'python3 "$CLAUDE_PROJECT_DIR/{HOOK_DIR}/{SCRIPT}" {mode}'


def rules_text(cfg: dict) -> str:
    """The guard's rules, plus the permission rules this install put into the settings file (`claude_deny`, `claude_ask`,
    `claude_allow`, so a later install or `--remove` takes out exactly those and nothing of yours)."""
    rules = guard.from_config(cfg)
    rules.update({f"claude_{k}": v for k, v in permission_rules(rules).items()})
    return json.dumps(rules, indent=2) + "\n"


def permission_rules(rules: dict) -> dict:
    return {"deny": claude_protect_rules(rules), "ask": list(ASK), "allow": list(ALLOW)}


def _previous(repo: Path) -> dict:
    """The permission rules an earlier install wrote: {"deny": [...], "ask": [...], "allow": [...]}."""
    try:
        d = json.loads((Path(repo) / HOOK_DIR / guard.RULES_FILE).read_text(encoding="utf-8"))
        return {k: list(d.get(f"claude_{k}") or []) for k in ("deny", "ask", "allow")}
    except (OSError, ValueError, AttributeError):
        return {}


def asks_first(repo: Path) -> bool:
    """Does Claude Code ask the person before `semipilot chat approve`?"""
    for private in (False, True):
        try:
            perms = _load(settings_path(repo, private)).get("permissions") or {}
        except ValueError:
            continue
        if set(ASK[:2]) <= set(perms.get("ask") or []):
            return True
    return False


def _load(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8") or "{}")
    except ValueError as e:
        raise ValueError(f"{path} is not valid JSON ({e}); fix it, then run `semipilot hooks` again")
    return data if isinstance(data, dict) else {}


def _strip_ours(entries: list) -> list:
    out = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            out.append(entry)
            continue
        hooks = [h for h in entry.get("hooks") or [] if MARKER not in str((h or {}).get("command", ""))]
        if hooks or not entry.get("hooks"):
            out.append({**entry, "hooks": hooks} if entry.get("hooks") is not None else entry)
    return [e for e in out if not (isinstance(e, dict) and e.get("hooks") == [])]


def merged_settings(existing: dict, cfg: dict, rules: dict, previous: Optional[dict] = None) -> dict:
    """`existing` with our hook entries and permission rules (re)placed and everything else kept as it was."""
    s = json.loads(json.dumps(existing))
    hooks = s.setdefault("hooks", {})
    hooks["PreToolUse"] = _strip_ours(hooks.get("PreToolUse")) + [
        {"matcher": PRE_MATCHER, "hooks": [{"type": "command", "command": hook_command("pre"), "timeout": 30}]}]
    post = _strip_ours(hooks.get("PostToolUse"))
    if (cfg.get("hooks") or {}).get("after_edit"):
        post.append({"matcher": POST_MATCHER, "hooks": [{"type": "command", "command": hook_command("post"),
                                                         "timeout": 120}]})
    if post:
        hooks["PostToolUse"] = post
    else:
        hooks.pop("PostToolUse", None)
    perms = s.setdefault("permissions", {})
    for kind, ours in rules.items():
        kept = [d for d in perms.get(kind) or [] if d not in (previous or {}).get(kind, [])]
        perms[kind] = kept + [d for d in ours if d not in kept]
    return s


def install(repo: Path, cfg: dict, private: Optional[bool] = None) -> list[tuple[str, Path]]:
    """Write the guard script, its rules and the settings entries. Idempotent. Returns [(action, path)]."""
    repo = Path(repo)
    private = bool(cfg.get("private")) if private is None else private
    report = []
    previous = _previous(repo)
    d = repo / HOOK_DIR
    d.mkdir(parents=True, exist_ok=True)
    script = resources.files("semipilot").joinpath("guard.py").read_text(encoding="utf-8")
    for path, text in ((d / SCRIPT, script), (d / guard.RULES_FILE, rules_text(cfg))):
        old = path.read_text(encoding="utf-8") if path.exists() else None
        if old != text:
            path.write_text(text, encoding="utf-8")
            report.append(("write" if old is None else "update", path))
        else:
            report.append(("skip", path))
    sp = settings_path(repo, private)
    existing = _load(sp)
    new = merged_settings(existing, cfg, permission_rules(guard.from_config(cfg)), previous)
    if new != existing:
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text(json.dumps(new, indent=2) + "\n", encoding="utf-8")
        report.append(("write" if not existing else "update", sp))
    else:
        report.append(("skip", sp))
    return report


def remove(repo: Path, cfg: dict) -> list[tuple[str, Path]]:
    """Take our entries out of both settings files and delete the guard files."""
    repo = Path(repo)
    report = []
    ours = _previous(repo)
    for private in (False, True):
        sp = settings_path(repo, private)
        s = _load(sp)
        if not s or MARKER not in json.dumps(s):
            continue
        hooks = s.get("hooks") or {}
        for event in ("PreToolUse", "PostToolUse"):
            if event in hooks:
                kept = _strip_ours(hooks[event])
                if kept:
                    hooks[event] = kept
                else:
                    hooks.pop(event)
        if "hooks" in s and not s["hooks"]:
            s.pop("hooks")
        perms = s.get("permissions") or {}
        for kind, mine in ours.items():
            if kind in perms:
                perms[kind] = [d for d in perms[kind] if d not in mine]
                if not perms[kind]:
                    perms.pop(kind)
        if "permissions" in s and not s["permissions"]:
            s.pop("permissions")
        sp.write_text(json.dumps(s, indent=2) + "\n", encoding="utf-8")
        report.append(("update", sp))
    for name in (SCRIPT, guard.RULES_FILE):
        p = repo / HOOK_DIR / name
        if p.exists():
            p.unlink()
            report.append(("remove", p))
    return report


def status(repo: Path, cfg: dict) -> dict:
    """{"installed", "current", "settings"}: are the hooks there, and do their rules match the config?"""
    repo = Path(repo)
    rules_file = repo / HOOK_DIR / guard.RULES_FILE
    sp = next((p for p in (settings_path(repo, False), settings_path(repo, True))
               if p.exists() and MARKER in p.read_text(encoding="utf-8")), None)
    installed = rules_file.exists() and (repo / HOOK_DIR / SCRIPT).exists() and sp is not None
    script_current = installed and (repo / HOOK_DIR / SCRIPT).read_text(encoding="utf-8") == \
        resources.files("semipilot").joinpath("guard.py").read_text(encoding="utf-8")
    current = installed and script_current and rules_file.read_text(encoding="utf-8") == rules_text(cfg)
    return {"installed": installed, "current": current, "settings": str(sp.relative_to(repo)) if sp else None}
