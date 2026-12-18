#!/usr/bin/env python3
"""semipilot guard — the rules that must hold, whichever agent is working.

The rules are `protect:` in .semipilot/config.yaml (plus `guardrails.protected_branches`):

    paths          files no agent may read or change (secrets: .env files, keys)
    commands       commands no agent may run (deploys, production migrations, forge CLIs)
    diff_patterns  text that must never be added to the repository (credentials)

This file uses nothing but Python's standard library, because it is used in two places:

- imported by semipilot: the loop scans every agent's change with `scan_change()` before anything is committed, and
  the harness adapters turn `paths` / `commands` into the agent CLI's own deny rules (`deny_rules()`);
- copied into a project as `.claude/hooks/semipilot_guard.py`, with the rules written next to it as
  `.claude/hooks/semipilot-guard.json` (`semipilot hooks`). Claude Code runs it before every tool call of an
  *interactive* session (`pre`) and after every edit (`post`: the project's formatter / linter). The loop does not
  load project settings, so these hooks never run inside it; there, the deny rules and the change scan hold.

Every block says why it blocked and what the way forward is, so neither an agent nor a person is left guessing.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Optional

RULES_FILE = "semipilot-guard.json"
RULES_VERSION = 1

WHY = {
    "paths": "files like this hold credentials; agents may neither read nor change them",
    "commands": "it reaches a system outside this machine (a deploy, a production database, the forge); only a "
                "person runs it",
    "push": "a protected branch changes only through a reviewed merge request",
    "diff": "credentials never go into the repository",
}
ROUTE = {
    "paths": "edit the file yourself. If it holds no secrets, take its pattern out of `protect.paths` in "
             ".semipilot/config.yaml",
    "commands": "run it yourself in a terminal, after reading what it will do. To let agents run it, take it out of "
                "`protect.commands` in .semipilot/config.yaml",
    "push": "push a feature branch and open a merge request (`semipilot mr <feature>` for a loop run)",
    "diff": "take the value out of the change and read it from the environment or a secret store. If the match is a "
            "false positive, narrow that pattern in `protect.diff_patterns` (`paths` / `exclude`) in "
            ".semipilot/config.yaml",
}
HOOK_NOTE = " (then `semipilot hooks` to refresh the Claude Code hooks)"

# Words that run the next word as the command (`npx vercel deploy` is `vercel deploy`).
WRAPPERS = {"sudo": 0, "env": 0, "command": 0, "nohup": 0, "time": 0, "exec": 0, "npx": 0, "bunx": 0,
            "pnpx": 0, "pnpm": ("dlx", "exec"), "yarn": ("dlx", "exec"), "bun": ("x",)}
# Other ways to write what Claude Code asks the person about (hooks.ASK): a path or `python -m` in front, or the answer file.
CHAT_DETOUR = re.compile(r"(/semipilot[\"']?|-m\s+semipilot(\.cli)?)\s+(--repo\s+\S+\s+)?chat\s+(approve|drop|work)\b"
                         r"|\bsemipilot\s+(--repo\s+\S+\s+chat\s+(approve|drop)|chat\s+work)\b|runs/chat/answer")
SEPARATORS = re.compile(r"\|\||&&|;|\||\n|&|\$\(|`|\(|\)")


# ----------------------------------------------------------------------------- rules
def normalize(protect: Optional[dict], protected_branches=None, after_edit=None) -> dict:
    """The `protect:` config section (and the two related settings) as one plain, JSON-ready rule set."""
    p = protect if isinstance(protect, dict) else {}

    def entries(key: str, field: str) -> list:
        out = []
        for item in p.get(key) or []:
            if isinstance(item, str) and item.strip():
                out.append({field: item.strip()})
            elif isinstance(item, dict) and str(item.get(field) or "").strip():
                d = {field: str(item[field]).strip()}
                if item.get("why"):
                    d["why"] = str(item["why"]).strip()
                out.append(d)
        return out

    patterns = []
    for i, item in enumerate(p.get("diff_patterns") or []):
        if isinstance(item, str):
            item = {"regex": item}
        if not isinstance(item, dict) or not item.get("regex"):
            continue
        patterns.append({"name": str(item.get("name") or f"pattern {i + 1}"), "regex": str(item["regex"]),
                         "why": str(item.get("why") or ""),
                         "paths": [str(x) for x in item.get("paths") or []],
                         "exclude": [str(x) for x in item.get("exclude") or []]})
    return {"version": RULES_VERSION, "paths": entries("paths", "glob"), "commands": entries("commands", "cmd"),
            "diff_patterns": patterns, "protected_branches": [str(b) for b in protected_branches or []],
            "after_edit": [str(c) for c in after_edit or [] if str(c).strip()]}


def from_config(cfg: dict) -> dict:
    return normalize(cfg.get("protect"), (cfg.get("guardrails") or {}).get("protected_branches"),
                     (cfg.get("hooks") or {}).get("after_edit"))


def validate(rules: dict) -> list[str]:
    """Problems with the rules (an invalid regex), as messages."""
    errors = []
    for p in rules.get("diff_patterns", []):
        try:
            re.compile(p["regex"])
        except re.error as e:
            errors.append(f"protect.diff_patterns: {p['name']!r} is not a valid regular expression: {e}")
    return errors


# ----------------------------------------------------------------------------- paths
def match_path(path: str, pattern: str) -> bool:
    """gitignore-like: a pattern without `/` matches a file or folder of that name at any depth; one with `/` is
    anchored at the project root; a trailing `/` means a folder (everything under it)."""
    path = path.replace("\\", "/").lstrip("/")
    while path.startswith("./"):
        path = path[2:]
    pat = pattern.replace("\\", "/").strip()
    pat = pat[2:] if pat.startswith("./") else pat
    folder = pat.endswith("/")
    pat = pat.rstrip("/").lstrip("/") if "/" in pat.rstrip("/") else pat.rstrip("/")
    parts = [x for x in path.split("/") if x]
    if not parts or not pat:
        return False
    if "/" not in pat:
        names = parts[:-1] if folder else parts
        return any(fnmatch.fnmatchcase(n, pat) for n in names)
    prefixes = ["/".join(parts[:i]) for i in range(1, len(parts) + (0 if folder else 1))]
    return any(fnmatch.fnmatchcase(x, pat) or fnmatch.fnmatchcase(x, pat.replace("**/", "")) for x in prefixes)


def path_rule(rules: dict, path: str) -> Optional[dict]:
    return next((r for r in rules.get("paths", []) if match_path(path, r["glob"])), None)


# ----------------------------------------------------------------------------- commands
def simple_commands(command: str) -> list[list[str]]:
    """A shell command line split into its simple commands, each as words (best effort, never raises)."""
    out = []
    for part in SEPARATORS.split(command or ""):
        part = part.strip()
        if not part:
            continue
        try:
            words = shlex.split(part, posix=True)
        except ValueError:
            words = part.split()
        if words:
            out.append(words)
    return out


def unwrap(words: list[str]) -> list[str]:
    """Drop leading `VAR=value` assignments and wrappers like `sudo`, `npx`, `pnpm dlx`."""
    w = list(words)
    changed = True
    while w and changed:
        changed = False
        while w and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w[0]):
            w.pop(0)
            changed = True
        if w and os.path.basename(w[0]) in WRAPPERS:
            sub = WRAPPERS[os.path.basename(w[0])]
            if sub == 0:
                w.pop(0)
                while w and w[0].startswith("-"):  # flags of the wrapper itself (`npx -y vercel`)
                    w.pop(0)
                changed = True
            elif len(w) > 1 and w[1] in sub:
                w = w[2:]
                changed = True
    if w:
        w[0] = os.path.basename(w[0])
    return w


def command_matches(words: list[str], rule: str) -> bool:
    """`rule` = words, then optional flags. The rule's words must open the command; its flags may come anywhere."""
    rw = rule.split()
    head = [x for x in rw if not x.startswith("-")]
    flags = [x for x in rw if x.startswith("-")]
    w = unwrap(words)
    if len(w) < len(head) or w[:len(head)] != head:
        return False
    return all(any(a == f or a.startswith(f + "=") for a in w[len(head):]) for f in flags)


def command_rule(rules: dict, command: str) -> Optional[dict]:
    for words in simple_commands(command):
        for r in rules.get("commands", []):
            if command_matches(words, r["cmd"]):
                return r
    return None


def push_target(rules: dict, command: str, current_branch: Optional[str]) -> Optional[str]:
    """The protected branch a `git push` in `command` would update, if any."""
    protected = set(rules.get("protected_branches") or [])
    if not protected:
        return None
    for words in simple_commands(command):
        w = unwrap(words)
        if len(w) < 2 or w[0] != "git":
            continue
        args = w[1:]
        while args and args[0] in ("-C", "-c"):  # git -C <dir> push …
            args = args[2:]
        if not args or args[0] != "push":
            continue
        rest = [a for a in args[1:] if not a.startswith("-")]
        refspecs = rest[1:]  # rest[0] is the remote
        if not refspecs:
            if current_branch in protected:
                return current_branch
            continue
        for spec in refspecs:
            dst = spec.split(":")[-1].lstrip("+")
            dst = dst[len("refs/heads/"):] if dst.startswith("refs/heads/") else dst
            if dst in protected or (dst == "HEAD" and current_branch in protected):
                return current_branch if dst == "HEAD" else dst
    return None


def paths_in_command(rules: dict, command: str) -> Optional[tuple]:
    """(word, rule) for a word of the command that names a protected file (`cat .env`)."""
    for words in simple_commands(command):
        for word in unwrap(words)[1:]:
            if word.startswith("-"):
                word = word.split("=", 1)[1] if "=" in word else ""
            for cand in re.split(r"[<>]", word):
                cand = cand.strip()
                if cand and not cand.startswith("$"):
                    r = path_rule(rules, cand)
                    if r:
                        return cand, r
    return None


# ----------------------------------------------------------------------------- change scan
def mask(text: str, start: int, end: int) -> str:
    """Enough of a match to recognise it, never the value: its first 4 characters (none for short matches)."""
    hit = text[start:end]
    return hit[:4] + "…" if len(hit) > 8 else "…"


def scan_change(rules: dict, changed_files: list[str], added: dict) -> list[dict]:
    """Findings for one change: protected files it touched, and added lines matching a diff pattern.
    `added` maps file → [(line number, text)]. A finding never carries the matched value, only where it is."""
    findings = []
    for f in changed_files:
        r = path_rule(rules, f)
        if r:
            findings.append({"kind": "paths", "file": f, "rule": r["glob"], "why": r.get("why") or WHY["paths"]})
    compiled = []
    for p in rules.get("diff_patterns", []):
        try:
            compiled.append((p, re.compile(p["regex"])))
        except re.error:
            continue
    for f, lines in added.items():
        for p, rx in compiled:
            if p["paths"] and not any(match_path(f, g) for g in p["paths"]):
                continue
            if any(match_path(f, g) for g in p["exclude"]):
                continue
            for n, text in lines:
                m = rx.search(text)
                if m:
                    findings.append({"kind": "diff", "file": f, "line": n, "rule": p["name"],
                                     "why": p["why"] or WHY["diff"], "sample": mask(text, m.start(), m.end())})
                    break
    return findings


def redact(rules: dict, text: str) -> str:
    """`text` with every diff-pattern match replaced — for output that is stored or pasted somewhere (check output
    in the checkpoint and the merge request)."""
    for p in rules.get("diff_patterns", []):
        try:
            text = re.sub(p["regex"], f"[redacted: {p['name']}]", text)
        except re.error:
            continue
    return text


def describe(findings: list[dict], hooks: bool = False) -> str:
    """One message for a set of findings: what, why, and the way forward."""
    parts, kinds = [], []
    for f in findings[:5]:
        where = f["file"] + (f":{f['line']}" if f.get("line") else "")
        if f["kind"] == "paths":
            parts.append(f"{where} is protected (`{f['rule']}`): {f['why']}")
        else:
            parts.append(f"{where} adds what looks like {f['rule']} ({f['sample']}): {f['why']}")
        kinds.append(f["kind"])
    if len(findings) > 5:
        parts.append(f"and {len(findings) - 5} more")
    note = HOOK_NOTE if hooks else ""
    routes = [ROUTE[k] + note for k in dict.fromkeys(kinds)]
    return "; ".join(parts) + ". Way forward: " + " / ".join(routes) + "."


# ----------------------------------------------------------------------------- tool calls (Claude Code hooks)
FILE_TOOLS = ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "NotebookRead")


def check_tool(rules: dict, tool: str, tool_input: dict, project_dir: str,
               current_branch: Optional[str] = None) -> Optional[str]:
    """Why this tool call must not run (None = fine)."""
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    if tool in FILE_TOOLS or tool == "Grep":  # Glob only lists names; Grep reads contents
        target = tool_input.get("file_path") or tool_input.get("notebook_path") or tool_input.get("path") or ""
        if target:
            rel = _relative(str(target), project_dir)
            r = path_rule(rules, rel)
            if r:
                return block("paths", f"{tool} on `{rel}`", r)
        return None
    if tool == "Bash":
        cmd = str(tool_input.get("command") or "")
        if CHAT_DETOUR.search(cmd):
            return ("semipilot guard blocked this command. Why: only the person approves or throws away a build, and Claude Code asks "
                    "them when the command is written plainly. Way forward: `semipilot chat approve \"<title>\"`, nothing before "
                    "`semipilot`.")
        r = command_rule(rules, cmd)
        if r:
            return block("commands", f"`{r['cmd']}`", r)
        branch = push_target(rules, cmd, current_branch)
        if branch:
            return block("push", f"`git push` to {branch}", {"why": WHY["push"]})
        hit = paths_in_command(rules, cmd)
        if hit:
            return block("paths", f"a command reading or writing `{hit[0]}`", hit[1])
    return None


def block(kind: str, what: str, rule: dict) -> str:
    note = HOOK_NOTE if kind in ("paths", "commands") else ""
    return (f"semipilot guard blocked {what}. Why: {rule.get('why') or WHY[kind]}. "
            f"Way forward: {ROUTE[kind]}{note}.")


def _relative(target: str, project_dir: str) -> str:
    try:
        p = Path(target)
        if p.is_absolute() and project_dir:
            return str(p.resolve().relative_to(Path(project_dir).resolve()))
    except (ValueError, OSError):
        pass
    return target


def _current_branch(cwd: str) -> Optional[str]:
    try:
        # symbolic-ref also names a branch with no commit yet; a detached HEAD has no branch to protect
        r = subprocess.run(["git", "symbolic-ref", "--short", "-q", "HEAD"], cwd=cwd or None, capture_output=True,
                           text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def load_rules(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def hook_pre(event: dict, rules: dict) -> tuple[int, str]:
    """(exit code, stderr) for a PreToolUse event: 2 blocks the call and shows the message to Claude."""
    project = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    tool = str(event.get("tool_name") or "")
    branch = _current_branch(project) if tool == "Bash" else None
    why = check_tool(rules, tool, event.get("tool_input") or {}, project, branch)
    return (2, why) if why else (0, "")


def hook_post(event: dict, rules: dict, timeout: int = 60) -> tuple[int, str]:
    """(exit code, stderr) for a PostToolUse event on an edit: run `after_edit` commands ({file} = the edited file).
    A failing command is reported to Claude (exit 2) so it can fix what it just wrote."""
    commands = rules.get("after_edit") or []
    tool_input = event.get("tool_input") or {}
    target = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not commands or not target:
        return 0, ""
    project = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    rel = _relative(str(target), project)
    for cmd in commands:
        line = cmd.replace("{file}", shlex.quote(rel))
        try:
            r = subprocess.run(line, shell=True, cwd=project, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return 2, f"semipilot guard: `{line}` took longer than {timeout}s after the edit of {rel}; keep hooks fast"
        if r.returncode != 0:
            tail = "\n".join((r.stdout + "\n" + r.stderr).strip().splitlines()[-30:])
            return 2, f"semipilot guard: `{line}` failed after the edit of {rel}. Fix it before going on:\n{tail}"
    return 0, ""


def main(argv: Optional[list] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    mode = argv[0] if argv else "pre"
    rules_path = Path(argv[1]) if len(argv) > 1 else Path(__file__).with_name(RULES_FILE)
    try:
        rules = load_rules(rules_path)
    except (OSError, ValueError) as e:
        # a missing rule file must not silently allow everything: say so, block nothing (exit 1 is non-blocking)
        print(f"semipilot guard: cannot read {rules_path} ({e}); run `semipilot hooks`", file=sys.stderr)
        return 1
    try:
        event = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        event = {}
    code, msg = hook_post(event, rules) if mode == "post" else hook_pre(event, rules)
    if msg:
        print(msg, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
