"""Agent runner for the PilotInLoop loop — harness-agnostic.

Responsibilities (handoff §4.2, §4.3, §4.6):
- one fresh agent process per call, built by the configured harness adapter (`harness.py`); session/resume and
  permission-bypass flags are refused
- per-call timeout and logging (prompt, stdout, stderr, exit code, duration, cost when the harness reports it)
- failure classification: ok | task_failure | transient | fatal | quota_exhausted | unknown
- retry with exponential backoff + jitter for transient failures
- circuit breaker on continuous / total outage
- raises HaltRun for fatal / quota / breaker so the orchestrator can stop cleanly

The interface is deliberately small:
    runner.run(role, prompt, attempt_label) -> CallResult      (CallResult.text is the agent's answer)
"""
from __future__ import annotations

import datetime as dt
import json
import random
import re
import shlex
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .activity import Activity, describe, limit, spent
from .harness import ForbiddenFlagError, Harness, get_harness, role_profile  # noqa: F401  (re-exported)
from .usage import Ledger

OK = "ok"
TASK_FAILURE = "task_failure"
TRANSIENT = "transient"
FATAL = "fatal"
QUOTA = "quota_exhausted"
UNKNOWN = "unknown"
# What the live line says about a call that did not end well.
KIND_WORDS = {TRANSIENT: "the agent service was busy", FATAL: "not logged in", QUOTA: "usage limit reached"}

AGENT_UNAVAILABLE = "agent_unavailable"


class HaltRun(Exception):
    """Raised when the run must stop. `reason` is one of the stop reasons in §9."""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


@dataclass
class CallResult:
    exit_code: int
    stdout: str
    stderr: str
    duration_s: float
    timed_out: bool = False
    kind: str = OK
    log_path: Optional[str] = None
    command: list = field(default_factory=list)
    text: str = ""            # the agent's answer (stdout for plain-text CLIs, `result` for JSON ones)
    meta: dict = field(default_factory=dict)
    usage: dict = field(default_factory=dict)   # what the call cost, as far as the CLI reports it (usage.py)

    @property
    def combined(self) -> str:
        """The text failure patterns are matched against. For a JSON-speaking harness that is the answer, its error
        list and stderr — never the raw JSON, whose telemetry numbers (`ttft_ms: 429`, …) would match status codes."""
        if self.meta:
            errs = self.meta.get("errors")
            return "\n".join(x for x in (self.text, errs if isinstance(errs, str) else "", self.stderr) if x)
        return f"{self.stdout}\n{self.stderr}"


@dataclass
class OutageTracker:
    """Tracks time lost to transient infra failures (§4.6 circuit breaker)."""

    max_continuous_s: float
    max_total_s: float
    continuous_s: float = 0.0
    total_s: float = 0.0
    transient_count: int = 0
    breaker_tripped: bool = False

    def add_wait(self, seconds: float) -> None:
        self.transient_count += 1
        self.continuous_s += seconds
        self.total_s += seconds

    def clear_continuous(self) -> None:
        self.continuous_s = 0.0

    def tripped(self) -> bool:
        if self.continuous_s > self.max_continuous_s or self.total_s > self.max_total_s:
            self.breaker_tripped = True
        return self.breaker_tripped

    def summary(self) -> dict:
        return {
            "transient_failures": self.transient_count,
            "total_outage_minutes": round(self.total_s / 60, 1),
            "breaker_tripped": self.breaker_tripped,
        }


def match_patterns(text: str, patterns: dict) -> Optional[str]:
    for kind in (FATAL, QUOTA, TRANSIENT):
        for pat in patterns.get(kind, []):
            if re.search(pat, text, re.IGNORECASE):
                return kind
    return None


def classify(result: CallResult, patterns: dict, harness: Optional[Harness] = None) -> str:
    """Classify a CLI outcome. Timeouts are task failures (the orchestrator decides what to do).

    A zero exit is OK unless the harness itself reports an error (`meta.is_error`, e.g. Claude Code's JSON result);
    such an error is classified by the patterns, and counts as a task failure when none match (max turns etc.)."""
    if result.timed_out:
        return TASK_FAILURE
    if result.exit_code == 0 and not result.meta.get("is_error"):
        return OK
    text = f"exit={result.exit_code}\n{result.combined}"
    kind = match_patterns(text, patterns)
    structured = harness.classify_meta(result.meta) if harness else None
    if structured == TRANSIENT and kind == QUOTA:  # a plan's usage limit is an HTTP 429 too: the message tells them apart
        return QUOTA
    if structured:
        return structured
    if kind:
        return kind
    return TASK_FAILURE if result.exit_code == 0 else UNKNOWN


def quota_reset(text: str, now: Optional[dt.datetime] = None) -> Optional[dt.datetime]:
    """When the usage limit resets, as far as the CLI's message says (None when it does not): `resets 3:45pm`,
    `resets at 15:45`, `resets 9am (Europe/Zurich)`, `resets Monday 9am`, `try again in 2 hours 5 minutes`, an ISO time
    or a unix timestamp. Clock times are local; a past one means tomorrow."""
    now = now or dt.datetime.now().astimezone()
    for m in re.finditer(r"\b(?:in|after)\s+(?:(\d+)\s*(?:hours?|hrs?|h)\b)?[\s,]*(?:and\s+)?(?:(\d+)\s*(?:minutes?|mins?|m)\b)?",
                         text, re.IGNORECASE):
        if m.group(1) or m.group(2):
            return now + dt.timedelta(hours=int(m.group(1) or 0), minutes=int(m.group(2) or 0))
    m = re.search(r"\b(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)", text)
    if m:
        try:
            t = dt.datetime.fromisoformat(m.group(1).replace("Z", "+00:00"))
            return t if t.tzinfo else t.replace(tzinfo=now.tzinfo)
        except ValueError:
            pass
    m = re.search(r"\b(1[6-9]\d{8})\b", text)
    if m:
        return dt.datetime.fromtimestamp(int(m.group(1)), tz=now.tzinfo)
    m = re.search(r"resets?\s+(?:at\s+|on\s+)?(?:(mon|tue|wed|thu|fri|sat|sun)[a-z]*,?\s+(?:at\s+)?)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?",
                  text, re.IGNORECASE)
    if not m or (not m.group(3) and not m.group(4)):
        return None
    hour, minute, half = int(m.group(2)), int(m.group(3) or 0), (m.group(4) or "").lower()
    if half:
        hour = hour % 12 + (12 if half == "pm" else 0)
    if hour > 23 or minute > 59:
        return None
    t = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if not m.group(1) and dt.timedelta(0) <= now - t < dt.timedelta(minutes=15):
        return now + dt.timedelta(minutes=2)  # it is resetting about now: look again soon, not tomorrow
    if m.group(1):
        day = ("mon", "tue", "wed", "thu", "fri", "sat", "sun").index(m.group(1).lower()[:3])
        t += dt.timedelta(days=(day - t.weekday()) % 7)
        return t if t > now else t + dt.timedelta(days=7)
    return t if t > now else t + dt.timedelta(days=1)


def _parse_retry_after(text: str) -> Optional[float]:
    m = re.search(r"retry[- ]after[:=\s]+(\d+)", text, re.IGNORECASE)
    return float(m.group(1)) if m else None


class Runner:
    def __init__(
        self,
        config: dict,
        log_dir: Path,
        sleep_fn: Callable[[float], None] = time.sleep,
        reset_tree_fn: Optional[Callable[[], None]] = None,
        cwd: Optional[Path] = None,
        env: Optional[dict] = None,
        harness: Optional[Harness] = None,
    ):
        self.cfg = config
        self.rcfg = config["runner"]
        self.icfg = config["infra"]
        self.harness = harness or get_harness(config)
        self.patterns = self.harness.failure_patterns()
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.sleep = sleep_fn
        self.reset_tree = reset_tree_fn or (lambda: None)
        self.cwd = cwd
        self.env = env
        self.outage = OutageTracker(
            max_continuous_s=float(self.icfg["max_outage_seconds"]),
            max_total_s=float(self.icfg["max_total_outage_seconds"]),
        )
        self.calls: list = []
        self.cost_usd: float = 0.0
        self.cost_by_role: dict = {}
        self.ledger = Ledger()         # calls, seconds and reported usage per role (usage.py)
        self.denials: dict = {}        # role → {"calls", "denied", "tools"}: tool calls the permission rules refused
        self._unknown_seen: set = set()
        self.quota_wait_s: float = 0.0   # time spent waiting for a usage limit to reset

    # ------------------------------------------------------------------ command
    def build(self, role: str, prompt: str, extra: Optional[list] = None):
        profile = role_profile(self.cfg, role)
        return self.harness.command(role, profile, prompt, str(self.log_dir / "cli"), extra)

    def build_command(self, role: str, prompt: str, extra: Optional[list] = None) -> list:
        return self.build(role, prompt, extra).argv

    # ------------------------------------------------------------------ invoke
    def invoke(self, role: str, prompt: str, attempt_label: str, extra: Optional[list] = None) -> CallResult:
        timeout = float(self.rcfg["call_timeout_seconds"])
        with Activity(describe(role, attempt_label, self.harness.model_for(role) or self.harness.name), timeout) as live:
            res = self._invoke(role, prompt, attempt_label, extra, timeout)
            cost = res.meta.get("total_cost_usd")
            cost = float(cost) if isinstance(cost, (int, float)) else None
            spent(cost)
            live.done("✓" if res.kind == OK else "!", cost, "" if res.kind == OK else KIND_WORDS.get(res.kind, "failed")
                      if not res.timed_out else "stopped: it took too long")
        return res

    def _invoke(self, role: str, prompt: str, attempt_label: str, extra: Optional[list], timeout: float) -> CallResult:
        inv = self.build(role, prompt, extra)
        log_path = self.log_dir / f"{attempt_label}.log"
        t0 = time.monotonic()
        started = time.time()
        timed_out = False
        stdin_kw = {"input": inv.stdin} if inv.stdin is not None else {"stdin": subprocess.DEVNULL}
        try:
            proc = subprocess.run(inv.argv, capture_output=True, text=True, timeout=timeout, cwd=self.cwd,
                                  env=self.env, **stdin_kw)
            code, out, err = proc.returncode, proc.stdout, proc.stderr
        except subprocess.TimeoutExpired as e:
            timed_out = True
            code = -9
            out = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
            err = (e.stderr or b"").decode() if isinstance(e.stderr, bytes) else (e.stderr or "")
        except FileNotFoundError:
            code, out, err = 127, "", f"{inv.argv[0]}: command not found — {self.harness.install_hint}"
        except OSError as e:  # e.g. E2BIG "Argument list too long": the CLI never started, retrying cannot help
            raise HaltRun("agent_start_failed", f"could not start {inv.argv[0]} for the {role} call: {e.strerror or e}"
                                                f" (prompt {len(prompt.encode('utf-8'))} bytes, "
                                                f"{len(' '.join(inv.argv).encode('utf-8'))} bytes of arguments)") from e
        dur = time.monotonic() - t0
        raw_out, raw_err = out, err
        out, err = self.harness.scrub(out, err)  # usage stats are neither the answer nor an error
        text, meta = self.harness.response(out)
        try:
            used = self.harness.usage(raw_out, raw_err, meta, started, self.cwd)
        except Exception:  # noqa: BLE001 — measuring a call must never fail it
            used = {}
        res = CallResult(exit_code=code, stdout=out, stderr=err, duration_s=dur, timed_out=timed_out,
                         log_path=str(log_path), command=inv.argv, text=text, meta=meta)
        res.kind = classify(res, self.patterns, self.harness)
        cost = meta.get("total_cost_usd")
        if isinstance(cost, (int, float)):
            self.cost_usd += float(cost)
            self.cost_by_role[role] = self.cost_by_role.get(role, 0.0) + float(cost)
        self.ledger.add(role, dur, used)
        n_denied = meta.get("permission_denials")
        if isinstance(n_denied, int) and n_denied > 0:
            d = self.denials.setdefault(role, {"calls": 0, "denied": 0, "tools": []})
            d["calls"] += 1
            d["denied"] += n_denied
            d["tools"] = sorted(set(d["tools"]) | set(meta.get("denied_tools") or []))
        res.usage = used
        self._write_log(log_path, role, prompt, res)
        call = {"label": attempt_label, "role": role, "kind": res.kind, "exit": code,
                "duration_s": round(dur, 1), "timed_out": timed_out,
                **({"cost_usd": round(float(cost), 4)} if isinstance(cost, (int, float)) else {}),
                **({"usage": used} if used else {})}
        self.calls.append(call)
        try:  # one line per call, for anyone measuring the loop (untracked, next to the call logs)
            with open(self.log_dir / "calls.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": round(started, 1), "harness": self.harness.name,
                                    "model": used.get("model") or self.harness.model_for(role) or None, **call}) + "\n")
        except OSError:
            pass
        return res

    def _write_log(self, path: Path, role: str, prompt: str, res: CallResult) -> None:
        shown = [a for a in res.command if a != prompt]
        body = [
            f"# harness: {self.harness.name}", f"# role: {role} ({role_profile(self.cfg, role)})",
            f"# kind: {res.kind}", f"# exit: {res.exit_code}", f"# duration_s: {res.duration_s:.1f}",
            f"# timed_out: {res.timed_out}", f"# meta: {json.dumps(res.meta)}", f"# usage: {json.dumps(res.usage)}",
            f"# command: {' '.join(shlex.quote(a) for a in shown)}",
            "", "## PROMPT", prompt, "", "## ANSWER", res.text, "", "## STDOUT", res.stdout, "", "## STDERR", res.stderr,
        ]
        path.write_text("\n".join(body), encoding="utf-8")

    # ------------------------------------------------------------------ retry policy
    def run(self, role: str, prompt: str, attempt_label: str, extra: Optional[list] = None) -> CallResult:
        """Invoke with the §4.6 policy. Returns only ok / task_failure results; raises HaltRun otherwise.

        The task's attempt counter is owned by the orchestrator and is NOT affected by transient retries.
        """
        delay = float(self.icfg["backoff_start_seconds"])
        cap = float(self.icfg["backoff_cap_seconds"])
        infra_try = 0
        while True:
            label = attempt_label if infra_try == 0 else f"{attempt_label}-infra{infra_try}"
            res = self.invoke(role, prompt, label, extra)
            kind = res.kind
            if kind in (OK, TASK_FAILURE):
                self.outage.clear_continuous()
                return res
            if kind == FATAL:
                self.reset_tree()
                raise HaltRun("auth_failure", _tail(res.combined))
            if kind == QUOTA:
                self.reset_tree()
                if not self.wait_for_quota(_tail(res.combined)):
                    raise HaltRun("quota_exhausted", _tail(res.combined))
                infra_try += 1
                continue
            if kind == UNKNOWN:
                sig = _tail(res.combined, 3)
                if not self.icfg.get("unknown_as_transient_once", True) or sig in self._unknown_seen:
                    res.kind = TASK_FAILURE
                    return res
                self._unknown_seen.add(sig)
            # transient (or unknown-once): reset, wait, retry the same call
            self.reset_tree()
            wait = _parse_retry_after(res.combined) if kind == TRANSIENT else None
            wait = wait if wait is not None else _jitter(delay)
            self.outage.add_wait(wait)
            if self.outage.tripped():
                raise HaltRun(AGENT_UNAVAILABLE, f"{self.harness.label}: outage breaker tripped after "
                                                 f"{self.outage.transient_count} transient failures")
            with Activity(f"the agent service is busy, trying again in {limit(wait)}"):
                self.sleep(wait)
            delay = min(delay * 2, cap)
            infra_try += 1

    def wait_for_quota(self, message: str) -> bool:
        """Sleep until the usage limit resets, then let the same call run again. The time comes from the CLI's message;
        without one, look again every `quota_poll_minutes`. False when waiting is off (`infra.wait_for_quota`) or would
        take longer than `max_quota_wait_hours` in all. The wait is not an attempt and not working time."""
        if not self.icfg.get("wait_for_quota"):
            return False
        now = dt.datetime.now().astimezone()
        reset = quota_reset(message, now)
        wait = (reset - now).total_seconds() + 60 if reset else float(self.icfg.get("quota_poll_minutes", 30)) * 60
        if self.quota_wait_s + wait > float(self.icfg.get("max_quota_wait_hours", 12)) * 3600:
            return False
        self.quota_wait_s += wait
        until = now + dt.timedelta(seconds=wait)
        hook = self.cfg.get("_on_wait")
        if hook:
            hook(until)
        # in short steps against the clock: a machine that slept through the reset continues as soon as it wakes
        for _ in range(int(wait // 60) + 1):
            if dt.datetime.now().astimezone() >= until:
                break
            self.sleep(60)
        return True

    # ------------------------------------------------------------------ helpers for parsing agent output
    @staticmethod
    def extract_json(text: str) -> Optional[dict]:
        """Find the first JSON object in agent output (tolerates ``` fences and chatter)."""
        fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
        candidates = [fenced.group(1)] if fenced else []
        start = text.find("{")
        if start != -1:
            candidates.append(text[start:text.rfind("}") + 1])
        for c in candidates:
            try:
                obj = json.loads(c)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                return obj
        return None


# Backwards-compatible name (v0.1 imported CopilotRunner).
CopilotRunner = Runner


def _jitter(delay: float) -> float:
    return delay * random.uniform(0.8, 1.2)


def _tail(text: str, n: int = 20) -> str:
    lines = [l for l in text.strip().splitlines() if l.strip()]
    return "\n".join(lines[-n:])
