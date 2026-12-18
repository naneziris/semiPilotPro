"""Harness adapters: the only code that knows which agent CLI runs the loop.

The orchestrator speaks in *roles* (planner, plan-fidelity-critic, plan-critic, test-writer, test-fixer, implementer,
reviewer, chore, health) and *permission profiles* (`read`, `write`, `none`). An adapter turns one role call into one fresh,
non-interactive process of its CLI and turns the CLI's output back into the agent's answer:

    adapter.command(role, profile, prompt, log_dir, extra) -> (argv, stdin_text | None)
    adapter.response(stdout)                               -> (text, meta)
    adapter.usage(stdout, stderr, meta, started, cwd)      -> what the call cost, as far as the CLI reports it

Everything harness-specific that a user might need to change — the executable, tool allow/deny rules per profile,
failure patterns — lives in `defaults.yaml` under `harnesses.<name>` and can be overridden in
`.semipilot/config.yaml`. Adding a harness = one subclass + one config block (see docs/architecture.md).

Guarantees every adapter keeps (tested):
- one fresh session per call: session/resume flags are refused (`forbidden_flags`);
- no permission bypass: flags that disable the allow/deny rules are refused;
- read-only roles cannot edit files; write roles cannot push, reset, clean, switch branches or reach the network.
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import guard
from . import usage as usage_mod

EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
# `effort: auto` — what a role gets, by the change's risk tier. Roles that decide what gets built (planner, critics,
# reviewer) think hard at every tier; the roles that work against locked tests and your checks scale with the tier.
AUTO_EFFORT = {
    "planner":              {"low": "high",   "medium": "high",   "high": "xhigh"},
    "plan-fidelity-critic": {"low": "high",   "medium": "high",   "high": "xhigh"},
    "plan-critic":          {"low": "high",   "medium": "high",   "high": "xhigh"},
    "reviewer":             {"low": "high",   "medium": "high",   "high": "xhigh"},
    "gate-critic":          {"low": "high",   "medium": "high",   "high": "xhigh"},
    "test-writer":          {"low": "medium", "medium": "medium", "high": "high"},
    "test-fixer":           {"low": "medium", "medium": "medium", "high": "high"},
    "implementer":          {"low": "medium", "medium": "medium", "high": "high"},
    "scoper":               {"low": "high",   "medium": "high",   "high": "xhigh"},
    "drafter":              {"low": "high",   "medium": "high",   "high": "xhigh"},
    "builder":              {"low": "medium", "medium": "medium", "high": "high"},
    "chore":                {"low": "low",    "medium": "low",    "high": "low"},
    "health":               {"low": "low",    "medium": "low",    "high": "low"},
}
# `model_preset: auto` — models per role where the CLI has stable names for them. Claude Code's aliases follow the
# newest model of each family. Copilot CLI's model list depends on the seat and its policies, so there `auto` leaves
# every role on the CLI's default (set `models:` yourself; docs/configuration.md#models has a starting point).
MODEL_PRESETS = {
    "claude": {"planner": "opus", "plan-fidelity-critic": "sonnet", "plan-critic": "opus", "reviewer": "opus", "gate-critic": "opus",
               "scoper": "opus", "drafter": "opus", "builder": "sonnet",
               "test-writer": "sonnet", "test-fixer": "sonnet", "implementer": "sonnet", "chore": "sonnet",
               "health": "haiku"},
    "copilot": {},
}


def step_up(effort: str, steps: int = 1, floor: str = "high") -> str:
    """`effort` raised by `steps` levels, never below `floor`, never above max."""
    i = EFFORT_LEVELS.index(effort) if effort in EFFORT_LEVELS else EFFORT_LEVELS.index("medium")
    i = max(i + steps, EFFORT_LEVELS.index(floor))
    return EFFORT_LEVELS[min(i, len(EFFORT_LEVELS) - 1)]


ROLES = ("planner", "plan-fidelity-critic", "plan-critic", "test-writer", "test-fixer", "implementer", "reviewer",
         "chore", "health", "gate-critic", "scoper", "drafter", "builder")
PROFILES = ("read", "write", "none")


class ForbiddenFlagError(ValueError):
    pass


class UnknownHarnessError(ValueError):
    pass


@dataclass
class Invocation:
    argv: list
    stdin: Optional[str] = None
    prompt_file: Optional[str] = None  # set when the prompt was too long for the command line (see CopilotHarness)


class Harness:
    """Base adapter. Subclasses set the class attributes and implement `_command` (and `response` if the CLI
    wraps its answer, e.g. in JSON)."""

    name = ""
    label = ""
    default_command = ""
    install_hint = ""
    login_hint = ""
    # Flags that would resume a session or bypass the permission rules. Merged with `runner.forbidden_flags`.
    hard_forbidden: tuple = ()

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.rcfg = cfg.get("runner") or {}
        self.hcfg = (cfg.get("harnesses") or {}).get(self.name) or {}
        # Set by the orchestrator: the change's risk tier (for `effort: auto`) and, for one call at a time, the
        # escalated model/effort of a task's last attempt (`escalate_on_retry`).
        self.tier: str = "low"
        self.escalated: bool = False

    # ------------------------------------------------------------------ config helpers
    @property
    def executable(self) -> list:
        cmd = self.rcfg.get("command") or self.hcfg.get("command") or self.default_command
        return shlex.split(cmd, posix=os.name != "nt") if isinstance(cmd, str) else list(cmd)  # keep C:\ paths

    def allow(self, profile: str) -> list:
        return list((self.hcfg.get("allow") or {}).get(profile) or [])

    def deny(self) -> list:
        """The harness deny-list plus the `protect:` rules (guard.py) in this CLI's syntax. Deny wins over allow."""
        out = list(self.hcfg.get("deny") or [])
        rules = guard.from_config(self.cfg)
        for r in self.protect_rules(rules):
            if r not in out:
                out.append(r)
        return out

    def protect_rules(self, rules: dict) -> list:
        """`protect.paths` / `protect.commands` as deny rules of this CLI (empty when it has no such rules)."""
        return []

    @staticmethod
    def command_words(cmd: str) -> str:
        """A protect command's words without its flags: deny-lists match the start of a command, so a rule like
        `supabase db reset --linked` is denied as `supabase db reset` (the hooks match the flags too)."""
        return " ".join(w for w in cmd.split() if not w.startswith("-"))

    def failure_patterns(self) -> dict:
        """The harness's own patterns plus the user's top-level `failure_patterns` (extra regexes per class)."""
        own = self.hcfg.get("failure_patterns") or {}
        extra = self.cfg.get("failure_patterns") or {}
        return {k: list(own.get(k) or []) + list(extra.get(k) or []) for k in set(own) | set(extra)}

    def base_model_for(self, role: str) -> str:
        """`models.<role>` if set, else `runner.model`, else the `model_preset` (auto) for this harness, else ''
        (the CLI's default)."""
        explicit = (self.cfg.get("models") or {}).get(role) or self.rcfg.get("model")
        if explicit:
            return str(explicit)
        if str(self.cfg.get("model_preset") or "none").lower() == "auto":
            return str(MODEL_PRESETS.get(self.name, {}).get(role) or "")
        return ""

    def model_for(self, role: str) -> str:
        """The model of this call: the role's model, or — on an escalated attempt — the stronger one."""
        if self.escalated:
            return self.escalated_model_for(role)
        return self.base_model_for(role)

    def escalated_model_for(self, role: str) -> str:
        """`escalate_on_retry.model.<role>` if set, else the planner's model (the strongest one you configured),
        else the role's own model (then only the effort goes up)."""
        esc = self.cfg.get("escalate_on_retry") or {}
        return str((esc.get("model") or {}).get(role) or self.base_model_for("planner") or self.base_model_for(role))

    def base_effort_for(self, role: str) -> str:
        """`effort.<role>`: a level, `auto` (from the role and the risk tier), or null/'' (no flag)."""
        raw = str((self.cfg.get("effort") or {}).get(role) or "").strip().lower()
        if raw in ("", "none", "null", "default"):
            return ""
        if raw == "auto":
            return AUTO_EFFORT.get(role, {}).get(self.tier if self.tier in ("low", "medium", "high") else "low", "")
        if raw not in EFFORT_LEVELS:
            raise ValueError(f"effort.{role}: {raw!r} is not one of {', '.join(EFFORT_LEVELS)}, auto or null")
        return raw

    def effort_for(self, role: str) -> str:
        base = self.base_effort_for(role)
        if self.escalated:
            esc = self.cfg.get("escalate_on_retry") or {}
            fixed = str(esc.get("effort") or "").strip().lower()
            if fixed in EFFORT_LEVELS:
                return fixed
            return step_up(base or "medium")
        return base

    def effort_args(self, role: str) -> list:
        """The effort flag for this call, or [] when no effort is set or the harness has no flag for it
        (`harnesses.<name>.effort_flag: null`)."""
        level = self.effort_for(role)
        flag = self.hcfg.get("effort_flag", "--effort")
        if not level or not flag:
            return []
        return [str(flag), level]

    def forbidden(self) -> set:
        return set(self.hard_forbidden) | set(self.rcfg.get("forbidden_flags") or []) | set(self.hcfg.get("forbidden_flags") or [])

    # ------------------------------------------------------------------ public API
    def command(self, role: str, profile: str, prompt: str, log_dir: str, extra: Optional[list] = None) -> Invocation:
        if profile not in PROFILES:
            raise ValueError(f"unknown permission profile {profile!r} for role {role!r}")
        inv = self._command(role, profile, prompt, log_dir)
        inv.argv += list(self.hcfg.get("extra_flags") or []) + list(self.rcfg.get("extra_flags") or []) + list(extra or [])
        self.guard(inv.argv, self.prompt_arg(inv, prompt))
        return inv

    def prompt_arg(self, inv: Invocation, prompt: str) -> str:
        """The command-line argument that carries the prompt (exempt from the flag guard)."""
        if inv.prompt_file:
            return pointer_prompt(inv.prompt_file)
        return prompt

    def health(self, prompt: str, log_dir: str) -> Invocation:
        return self.command("health", "none", prompt, log_dir)

    def response(self, stdout: str) -> tuple[str, dict]:
        """(the agent's answer, metadata such as cost). Plain-text CLIs return stdout as-is."""
        return stdout, {}

    def classify_meta(self, meta: dict) -> Optional[str]:
        """A failure class from structured output, when the CLI reports one (None = fall back to the patterns).
        Returns one of the runner's kinds: task_failure | transient | fatal | quota_exhausted."""
        return None

    def usage(self, stdout: str, stderr: str, meta: dict, started: float, cwd: Optional[str] = None) -> dict:
        """What the call cost, normalised (see usage.py): any of cost_usd, premium_requests, input_tokens,
        output_tokens, cached_tokens, api_seconds, model. `started` is time.time() when the process was launched.
        {} when the CLI reports nothing."""
        return {}

    def scrub(self, stdout: str, stderr: str) -> tuple[str, str]:
        """stdout/stderr without anything the CLI prints that is neither the answer nor an error (usage stats).
        The failure patterns are matched against the scrubbed text."""
        return stdout, stderr

    def guard(self, argv: list, prompt: str) -> None:
        forbidden = self.forbidden()
        for arg in argv[1:]:
            if arg == prompt:
                continue
            for f in forbidden:
                if arg == f or arg.startswith(f + "="):
                    raise ForbiddenFlagError(
                        f"refusing to build a {self.label} command line containing {f!r}: one fresh session per call "
                        "with the permission rules in force is a hard requirement")

    def _command(self, role: str, profile: str, prompt: str, log_dir: str) -> Invocation:  # pragma: no cover
        raise NotImplementedError


DEFAULT_PROMPT_FILE_THRESHOLD = 96 * 1024


def write_prompt_file(prompt: str, role: str, log_dir: str) -> str:
    """Write a long prompt next to the call logs (`<run>/prompts/`, git-ignored with the run) and return its path."""
    folder = Path(log_dir).parent / "prompts"
    folder.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(prompt.encode("utf-8")).hexdigest()[:10]
    path = folder / f"{role}-{digest}.md"
    path.write_text(prompt, encoding="utf-8")
    return str(path.resolve())


def pointer_prompt(path: str) -> str:
    return (f"Your full instructions for this task are in the file `{path}`. Read that whole file first with your "
            "read tool, then follow it exactly as if it were this message. It is long because it carries the context "
            "you need; do not skip any part of it.")


class CopilotHarness(Harness):
    """GitHub Copilot CLI: `copilot -p <prompt> -s --no-ask-user` with `--allow-tool` / `--deny-tool` rules."""

    name = "copilot"
    label = "GitHub Copilot CLI"
    default_command = "copilot"
    install_hint = "install the GitHub Copilot CLI (https://docs.github.com/copilot/how-tos/use-copilot-agents/use-copilot-cli) and run `copilot login`"
    login_hint = "copilot login"
    hard_forbidden = ("--resume", "--continue", "--session-id", "-r", "--allow-all-tools", "--allow-all-paths",
                      "--allow-all", "--yolo")

    # The prompt goes on the command line (`-p <prompt>`). Operating systems cap one argument (Linux: 128 KiB) and
    # the whole command line plus environment (macOS: ~1 MiB); past that the CLI never starts ("argument list too
    # long"). A prompt above `prompt_file_threshold` bytes is written to a file in the run folder instead, and the
    # agent is told to read it — every profile that gets long prompts has the `read` tool.
    def _command(self, role, profile, prompt, log_dir):
        threshold = int(self.hcfg.get("prompt_file_threshold") or DEFAULT_PROMPT_FILE_THRESHOLD)
        prompt_file = None
        if len(prompt.encode("utf-8")) > threshold:
            prompt_file = write_prompt_file(prompt, role, log_dir)
            arg = pointer_prompt(prompt_file)
        else:
            arg = prompt
        argv = self.executable + ["-p", arg] + (["-s"] if self.silent else []) + ["--no-ask-user"]
        if self.model_for(role):
            argv += ["--model", self.model_for(role)]
        argv += self.effort_args(role)
        allow = self.allow(profile)
        if prompt_file and "read" not in allow:
            allow.append("read")  # it has to read its own instructions
        argv += [f"--allow-tool={t}" for t in allow]
        argv += [f"--deny-tool={t}" for t in self.deny()]
        argv += ["--log-dir", str(log_dir)]
        return Invocation(argv, prompt_file=prompt_file)

    # ---- usage. Copilot CLI reports premium requests, tokens per model and API time in two places:
    #   - the `session.shutdown` event of the session's events.jsonl under ~/.copilot/session-state (read after the
    #     call; nothing about the call itself changes), and
    #   - a stats block printed at exit, which --silent suppresses. `usage.silent: false` drops --silent so the block
    #     is printed; it is then parsed and cut from the answer.
    # `usage.source`: auto (stats block if printed, else the session file) | session | stats | off.
    @property
    def ucfg(self) -> dict:
        u = self.hcfg.get("usage")
        return u if isinstance(u, dict) else {}

    @property
    def silent(self) -> bool:
        return bool(self.ucfg.get("silent", True))

    def usage(self, stdout, stderr, meta, started, cwd=None):
        source = str(self.ucfg.get("source") or "auto").lower()
        if source == "off":
            return {}
        found: dict = {}
        if source in ("auto", "stats"):
            found = usage_mod.parse_copilot_stats(f"{stdout}\n{stderr}")
        if not found and source in ("auto", "session"):
            found = usage_mod.read_copilot_session(str(self.ucfg.get("session_state_dir") or "~/.copilot/session-state"),
                                                   started, str(cwd) if cwd else None)
        return found

    def scrub(self, stdout, stderr):
        return usage_mod.strip_copilot_stats(stdout), usage_mod.strip_copilot_stats(stderr)

    def protect_rules(self, rules: dict) -> list:
        # Copilot CLI's tool rules have no per-path form for reads: `protect.paths` is enforced on changes only (the
        # orchestrator's change scan). Commands become `shell(<words>)`, which also covers their subcommands.
        return [f"shell({self.command_words(r['cmd'])})" for r in rules.get("commands", []) if self.command_words(r["cmd"])]


class ClaudeCodeHarness(Harness):
    """Claude Code: `claude -p --output-format json` with the prompt on stdin, `--permission-mode dontAsk` (anything
    not explicitly allowed is denied, never prompted) and `--allowedTools` / `--disallowedTools` rules (deny wins)."""

    name = "claude"
    label = "Claude Code"
    default_command = "claude"
    install_hint = "install Claude Code (https://code.claude.com/docs) and log in once with `claude`"
    login_hint = "claude  (then /login)"
    hard_forbidden = ("--resume", "-r", "--continue", "-c", "--session-id", "--fork-session",
                      "--dangerously-skip-permissions", "--allow-dangerously-skip-permissions")

    def _command(self, role, profile, prompt, log_dir):
        mode = (self.hcfg.get("permission_mode") or {}).get(profile) or "dontAsk"
        if mode == "bypassPermissions":
            raise ForbiddenFlagError("permission_mode bypassPermissions would disable the deny rules; not allowed")
        argv = self.executable + ["-p", "--output-format", "json", "--no-session-persistence", "--permission-mode", mode]
        if self.hcfg.get("bare"):  # smaller startup context per call; needs ANTHROPIC_API_KEY (no subscription login)
            argv += ["--bare"]
        if self.model_for(role):
            argv += ["--model", self.model_for(role)]
        argv += self.effort_args(role)
        max_turns = (self.hcfg.get("max_turns") or {}).get(profile)
        if max_turns:
            argv += ["--max-turns", str(max_turns)]
        budget = self.hcfg.get("max_budget_usd_per_call")
        if budget:
            argv += ["--max-budget-usd", str(budget)]
        sources = self.hcfg.get("setting_sources")
        if sources is not None:  # "" = ignore user/project/local settings, so their allow rules cannot widen a profile
            argv += ["--setting-sources", str(sources)]
        allow = self.allow(profile)
        if allow:
            argv += ["--allowedTools", *allow]
        deny = self.deny() + self.state_dir_rules()
        if deny:
            argv += ["--disallowedTools", *deny]
        return Invocation(argv, stdin=prompt)

    def protect_rules(self, rules: dict) -> list:
        return claude_protect_rules(rules)

    def state_dir_rules(self) -> list:
        """Deny file tools on the orchestrator's state dir (plan.json lives there during a run). Claude Code's file
        rules are path-scoped: `~/…` is the home directory, `//…` an absolute path."""
        sd = str(self.cfg.get("state_dir") or "~/.semipilot/state").rstrip("/")
        if sd.startswith("~/"):
            pattern = sd
        elif sd.startswith("/"):
            pattern = "/" + sd
        else:
            return []
        return [f"Read({pattern}/**)", f"Edit({pattern}/**)"]

    def response(self, stdout: str) -> tuple[str, dict]:
        """`--output-format json` prints one JSON object whose `result` is the agent's answer. Parse defensively: the
        documented fields are `result`, `session_id` and `total_cost_usd`; `is_error`, `subtype`, `num_turns`,
        `api_error_status` and `permission_denials` were observed on Claude Code 2.1.304 and are used when present."""
        text = stdout.strip()
        obj = None
        try:
            obj = json.loads(text)
        except ValueError:
            # tolerate leading noise: take the last line that parses as a JSON object
            for line in reversed(text.splitlines()):
                line = line.strip()
                if line.startswith("{"):
                    try:
                        obj = json.loads(line)
                        break
                    except ValueError:
                        continue
        if not isinstance(obj, dict):
            return stdout, {}
        if isinstance(obj.get("result"), str):
            answer = obj["result"]
        elif obj.get("structured_output") is not None:
            answer = json.dumps(obj["structured_output"])
        else:
            answer = ""
        meta = {k: obj[k] for k in ("is_error", "subtype", "total_cost_usd", "num_turns", "api_error_status") if k in obj}
        used = usage_mod.claude_usage(obj)
        if used:
            meta["usage"] = used
        if isinstance(obj.get("permission_denials"), list):
            meta["permission_denials"] = len(obj["permission_denials"])
            meta["denied_tools"] = sorted({str(d.get("tool_name")) for d in obj["permission_denials"]
                                           if isinstance(d, dict) and d.get("tool_name")})
        if obj.get("errors"):
            errs = obj["errors"]
            meta["errors"] = "\n".join(map(str, errs)) if isinstance(errs, list) else str(errs)
        return answer, meta

    def usage(self, stdout, stderr, meta, started, cwd=None):
        return dict(meta.get("usage") or {})

    def classify_meta(self, meta: dict) -> Optional[str]:
        """Claude Code reports why a call failed: `subtype` error_max_turns / error_max_budget_usd are the caps the
        loop set (the task's problem, not an outage); `api_error_status` carries the HTTP status of an API failure."""
        sub = str(meta.get("subtype") or "")
        if sub.startswith("error_max"):
            return "task_failure"
        status = meta.get("api_error_status")
        try:
            status = int(status) if status is not None else None
        except (TypeError, ValueError):
            status = None
        if status in (401, 403):
            return "fatal"
        if status == 429 or (status is not None and 500 <= status <= 599):
            return "transient"
        return None


def claude_path_patterns(glob: str) -> list:
    """A protect path (gitignore-like) as Claude Code permission paths: no `/` = at any depth (`**/x`), else
    relative to the project (`./x`); a folder also covers everything under it."""
    g = glob.strip()
    folder = g.endswith("/")
    g = g.rstrip("/")
    g = g[2:] if g.startswith("./") else g
    if not g:
        return []
    base = f"**/{g}" if "/" not in g else ("./" + g.lstrip("/") if not g.startswith("**/") else g)
    return [base + "/**"] if folder else [base]


def claude_protect_rules(rules: dict) -> list:
    """`protect:` as Claude Code deny rules: Read/Edit per protected path (Edit covers every file-editing tool),
    Bash per protected command."""
    out = []
    for r in rules.get("paths", []):
        for pat in claude_path_patterns(r["glob"]):
            out += [f"Read({pat})", f"Edit({pat})"]
    for r in rules.get("commands", []):
        words = Harness.command_words(r["cmd"])
        if words:
            out += [f"Bash({words})", f"Bash({words} *)"]
    return out


HARNESSES = {h.name: h for h in (CopilotHarness, ClaudeCodeHarness)}
ALIASES = {"copilot-cli": "copilot", "github-copilot": "copilot", "claude-code": "claude", "claudecode": "claude"}


def harness_name(cfg: dict) -> str:
    raw = str(cfg.get("harness") or "copilot").strip().lower()
    return ALIASES.get(raw, raw)


def get_harness(cfg: dict) -> Harness:
    name = harness_name(cfg)
    if name not in HARNESSES:
        raise UnknownHarnessError(f"unknown harness {name!r}; supported: {', '.join(sorted(HARNESSES))}")
    return HARNESSES[name](cfg)


def role_profile(cfg: dict, role: str) -> str:
    return str((cfg.get("roles") or {}).get(role) or ("none" if role == "health" else "read"))
