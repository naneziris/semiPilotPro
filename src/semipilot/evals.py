"""`semipilot eval` — harness evals: does a change to the setup (instructions, skills, hooks, roles, models, the
knowledge layer) make the loop better or worse at real work?

These test the coding setup, not a product. Each task is a piece of past work with a known good outcome:

    harness-evals/
      evals.yaml                  optional: runs per task (default 3), the default variants
      <task>/
        task.yaml                 description, where the code comes from, setup, the acceptance commands
        change/                   an OpenSpec change folder (semipilot schema): what the loop gets. `semipilot eval
                                  --from-change <id>` and every finished stage make such a task from an archived change
        open-questions.md         optional: the planner's questions, answered (else the run logs assumptions)
        repo/                     the code before the work (or `source: {git: <path or url>, ref: <commit>}`)
        hidden/                   optional: files copied in only after the run, e.g. acceptance tests the
                                  agents never see
      variants/<name>/            optional: what a variant changes — config.yaml (merged over the config) and
                                  files/ (copied over the code before the run, e.g. a knowledge layer or a
                                  CLAUDE.md to compare)
      results/                    one JSON file per eval run (commit them: they are the history)

Every trial is a fresh copy of the code in a temporary folder, run with `semipilot run <task> --no-questions` as a
separate process — exactly what a person would run — then the acceptance commands decide pass or fail. A trial
passes when the run completed and every acceptance command exits 0.

Agents are not deterministic: one run per task says little. The report gives each task's passes out of its runs
and, when two variants or a baseline are compared, how big a difference has to be before it is more than noise.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional

from ._yaml import yaml
from .config import _deep_merge

EVAL_DIR = "harness-evals"
DEFAULT_RUNS = 3
TASK_TEMPLATE = """# One past task for `semipilot eval` (docs/evals.md). Keep it small: one feature the loop should finish in one run.
description: "{name}: what the task is, in one line"

# Where the code before the work comes from: `repo` (the repo/ folder next to this file) or a commit of a repository:
#   source: {{git: "../..", ref: "<commit before the work was done>"}}
source: repo

# Commands run in the copy before the loop starts (not timed, not counted), e.g. installing dependencies.
setup: []

# Merged over the project's .semipilot/config.yaml for this task (e.g. the checks of that codebase).
config: {{}}

# The acceptance commands: run after the loop, with hidden/ copied in. All must exit 0 for a pass.
accept:
  - "echo 'replace with the command that proves the work was done'; exit 1"

timeout_minutes: 60
"""
CHANGE_TEMPLATE = {
    ".openspec.yaml": "schema: semipilot\n",
    "proposal.md": """# Proposal: {name}

## Why

What was asked for in the original task, as it was written then.

## What Changes

- The behaviour that was added.

## Capabilities

### New Capabilities
- `{name}`: what it covers

### Modified Capabilities

## Impact

- The modules it touched.

## Risk

low — what the tests would not catch.
""",
    "specs/{name}/spec.md": """# Spec Delta

## Purpose

What this part of the system is for.

## ADDED Requirements

### Requirement: The behaviour
The system SHALL do what was asked.

#### Scenario: The case that proves it [check: test_{slug}]
- **WHEN** it is used
- **THEN** the expected result is there
""",
    "tasks.md": """# Tasks

## 1. Work

- [ ] 1.1 Build it; verify test_{slug} passes
""",
}


class EvalError(Exception):
    pass


def eval_dir(repo: Path) -> Path:
    return Path(repo) / EVAL_DIR


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-") or "task"


def load_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise EvalError(f"{path} must be a mapping")
    return data


def suite_settings(repo: Path) -> dict:
    return load_yaml(eval_dir(repo) / "evals.yaml")


def tasks(repo: Path) -> list[dict]:
    """Every task folder, with its settings and the problems that keep it from running."""
    root = eval_dir(repo)
    out = []
    if not root.is_dir():
        return out
    for d in sorted(p for p in root.iterdir() if p.is_dir() and p.name not in ("variants", "results")
                    and not p.name.startswith(".")):
        problems = []
        try:
            t = load_yaml(d / "task.yaml")
        except Exception as e:  # noqa: BLE001 — a broken task is listed with its problem, the others still run
            t, problems = {}, [f"task.yaml: {e}"]
        if not (d / "task.yaml").exists():
            problems.append("no task.yaml")
        if not (change_dir(d, t) / "proposal.md").exists():
            problems.append("no change/ (an OpenSpec change folder)" + (
                ": requirements.md tasks are from before 0.7 — make them again with `semipilot eval --from-change <id>`"
                if (d / "requirements.md").exists() else ""))
        if str(t.get("status") or "").lower() == "draft":
            problems.append("draft: " + str(t.get("draft_reason") or "the hidden acceptance test is not proven yet — "
                                             "finish hidden/ and `accept`, then remove `status: draft`"))
        src = t.get("source", "repo")
        if src == "repo" and not (d / "repo").is_dir():
            problems.append("no repo/ folder (or set `source: {git: ..., ref: ...}`)")
        if not t.get("accept"):
            problems.append("no `accept` commands: nothing would decide pass or fail")
        out.append({"name": d.name, "dir": d, "task": t, "problems": problems})
    return out


def change_dir(d: Path, t: dict) -> Path:
    """The task's OpenSpec change: its own `change/` folder, or the archived change it names (`change:`, relative to the
    project), so that a finished stage does not keep the same files twice."""
    if t.get("change") and not (d / "change").is_dir():
        return d.parent.parent / str(t["change"])
    return d / "change"


def variants(repo: Path, names: Optional[list[str]]) -> list[dict]:
    """The variants to compare: `base` (the project as it is) and any folder under variants/."""
    root = eval_dir(repo) / "variants"
    names = list(names or suite_settings(repo).get("variants") or ["base"])
    out = []
    for n in names:
        d = root / n
        if n != "base" and not d.is_dir():
            raise EvalError(f"no variant {n!r}: expected {d.relative_to(repo)}/ with config.yaml and/or files/")
        out.append({"name": n, "dir": d if d.is_dir() else None,
                    "config": load_yaml(d / "config.yaml") if d.is_dir() else {}})
    return out


def new_task(repo: Path, name: str) -> Path:
    d = eval_dir(repo) / slug(name)
    if d.exists():
        raise EvalError(f"{d.relative_to(repo)} exists already")
    (d / "repo").mkdir(parents=True)
    (d / "hidden").mkdir()
    (d / "task.yaml").write_text(TASK_TEMPLATE.format(name=slug(name)), encoding="utf-8")
    for rel, text in CHANGE_TEMPLATE.items():
        p = d / "change" / rel.format(name=slug(name))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text.format(name=slug(name), slug=slug(name).replace("-", "_")), encoding="utf-8")
    return d


# ----------------------------------------------------------------------------- one trial
def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def _copy_tree(src: Path, dst: Path) -> None:
    for p in src.rglob("*"):
        rel = p.relative_to(src)
        if ".git" in rel.parts:
            continue
        target = dst / rel
        if p.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)


def prepare(task: dict, variant: dict, project_user_cfg: dict, work: Path, state_dir: Path) -> Path:
    """A fresh repository with the task's code, the variant's files and the trial's config, committed."""
    t, tdir = task["task"], task["dir"]
    code = work / "code"
    src = t.get("source", "repo")
    if isinstance(src, dict) and src.get("git"):
        origin = str(src["git"])
        if not re.match(r"^[a-z]+://|^git@", origin):
            origin = str((tdir / origin).resolve())
        r = subprocess.run(["git", "clone", "-q", origin, str(code)], capture_output=True, text=True)
        if r.returncode != 0:
            raise EvalError(f"{task['name']}: git clone {origin} failed: {r.stderr.strip()[-300:]}")
        if src.get("ref"):
            r = _git(code, "checkout", "-q", "-B", "main", str(src["ref"]))
            if r.returncode != 0:
                raise EvalError(f"{task['name']}: no commit {src['ref']} in {origin}")
        _git(code, "remote", "remove", "origin")
    else:
        code.mkdir(parents=True)
        _copy_tree(tdir / "repo", code)
        _git(code, "init", "-q", "-b", "main")
    _git(code, "config", "user.email", "eval@semipilot.local")
    _git(code, "config", "user.name", "semipilot eval")
    if variant.get("dir") and (variant["dir"] / "files").is_dir():
        _copy_tree(variant["dir"] / "files", code)
    cfg = _deep_merge(copy.deepcopy(project_user_cfg), t.get("config") or {})
    cfg = _deep_merge(cfg, variant.get("config") or {})
    cfg["state_dir"] = str(state_dir)
    cfg.setdefault("forge", {})["open_mr"] = "manual"
    sp = code / ".semipilot"
    sp.mkdir(parents=True, exist_ok=True)
    feat = install_change(change_dir(tdir, t), code, slug(task["name"])) / "semipilot"
    (sp / "config.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    (sp / ".gitignore").write_text("runs/\nlast-run\n", encoding="utf-8")
    if (tdir / "open-questions.md").exists():
        shutil.copy2(tdir / "open-questions.md", feat / "open-questions.md")
    for cmd in t.get("setup") or []:
        r = subprocess.run(str(cmd), shell=True, cwd=code, capture_output=True, text=True)
        if r.returncode != 0:
            raise EvalError(f"{task['name']}: setup `{cmd}` failed: {(r.stdout + r.stderr).strip()[-300:]}")
    _git(code, "add", "-A")
    _git(code, "commit", "-q", "--no-verify", "-m", "eval: starting point")
    return code


def run_trial(task: dict, variant: dict, project_user_cfg: dict, n: int, keep: bool = False,
              python: Optional[str] = None, log=print) -> dict:
    """One fresh copy, one loop run, the acceptance commands. Never raises for a failed trial: it is a result."""
    t = task["task"]
    work = Path(tempfile.mkdtemp(prefix=f"semipilot-eval-{slug(task['name'])}-"))
    row = {"task": task["name"], "variant": variant["name"], "run": n, "passed": False, "stop_reason": None,
           "accept": [], "minutes": None, "cost_usd": None, "premium_requests": None, "calls": None, "error": None}
    t0 = time.monotonic()
    try:
        code = prepare(task, variant, project_user_cfg, work, work / "state")
        env = dict(os.environ)
        pkg = str(Path(__file__).resolve().parent.parent)
        env["PYTHONPATH"] = pkg + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        limit = float(t.get("timeout_minutes") or 60) * 60
        try:
            r = subprocess.run([python or sys.executable, "-m", "semipilot", "run", slug(task["name"]), "--no-questions"],
                               cwd=code, env=env, capture_output=True, text=True, timeout=limit, stdin=subprocess.DEVNULL)
            (work / "run.log").write_text(r.stdout + "\n" + r.stderr, encoding="utf-8")
        except subprocess.TimeoutExpired:
            row["error"] = f"the run took longer than {limit / 60:g} min"
        progress = progress_file(code, task)
        if progress.exists():
            p = json.loads(progress.read_text(encoding="utf-8"))
            row["stop_reason"] = p.get("stop_reason")
            budget = p.get("budget") or {}
            total = ((budget.get("usage") or {}).get("total")) or {}
            row["cost_usd"] = budget.get("cost_usd") or total.get("cost_usd")
            row["premium_requests"] = total.get("premium_requests")
            row["calls"] = total.get("calls")
        if (task["dir"] / "hidden").is_dir():
            _copy_tree(task["dir"] / "hidden", code)
        for cmd in t.get("accept") or []:
            a = subprocess.run(str(cmd), shell=True, cwd=code, capture_output=True, text=True)
            row["accept"].append({"cmd": str(cmd), "passed": a.returncode == 0,
                                  "tail": "\n".join((a.stdout + a.stderr).strip().splitlines()[-8:])})
        row["passed"] = row["stop_reason"] == "completed" and bool(row["accept"]) and all(x["passed"] for x in row["accept"])
    except EvalError as e:
        row["error"] = str(e)
    finally:
        row["minutes"] = round((time.monotonic() - t0) / 60, 2)
        if keep:
            row["workdir"] = str(work)
        else:
            shutil.rmtree(work, ignore_errors=True)
    log(f"  {variant['name']:<12} {task['name']:<28} run {n}: {'PASS' if row['passed'] else 'fail'}"
        f" ({row['stop_reason'] or row['error'] or '?'}, {row['minutes']:g} min{_cost_text(row)})")
    return row


def progress_file(code: Path, task: dict) -> Path:
    return code / "openspec" / "changes" / slug(task["name"]) / "semipilot" / "implementation-progress.json"


def install_change(src: Path, code: Path, change_id: str) -> Path:
    """Put an eval task's change folder into the trial copy as an active, approved OpenSpec change with every
    tasks.md box empty, plus the semipilot schema if the code lacks it. The task is the person's own choice of past
    work, so it counts as approved."""
    from . import openspec as osm
    dest = code / "openspec" / "changes" / change_id
    if dest.exists():
        shutil.rmtree(dest)
    _copy_tree(src, dest)
    keep = {"open-questions.md"}
    for f in (dest / "semipilot").glob("*") if (dest / "semipilot").is_dir() else []:
        if f.name not in keep:
            f.unlink() if f.is_file() else shutil.rmtree(f)
    ch = osm.Change(code, change_id, dest)
    ch.set_done(set())
    schema = code / "openspec" / "schemas" / osm.SCHEMA_NAME
    if not schema.exists():
        from .initcmd import schema_source
        shutil.copytree(schema_source(), schema)
    if not (code / "openspec" / "config.yaml").exists():
        (code / "openspec").mkdir(exist_ok=True)
        (code / "openspec" / "config.yaml").write_text(f"schema: {osm.SCHEMA_NAME}\n", encoding="utf-8")
    ch.write_approval("semipilot eval", ch.risk()[0] or "low")
    return dest


def normalized_cost(row: dict, price: Optional[float]) -> Optional[float]:
    """Dollars per trial whatever the harness reports: Claude Code reports dollars, Copilot premium requests
    (priced with `cost.premium_request_usd`). None when neither is known."""
    if isinstance(row.get("cost_usd"), (int, float)) and row["cost_usd"]:
        return float(row["cost_usd"])
    if isinstance(row.get("premium_requests"), (int, float)) and price:
        return round(float(row["premium_requests"]) * price, 4)
    return None


def variant_setup(project_user_cfg: dict, variant: dict) -> dict:
    """The harness and models a variant actually runs with (its config merged over the project's)."""
    from .config import load_defaults
    eff = _deep_merge(_deep_merge(load_defaults(), project_user_cfg or {}), variant.get("config") or {})
    models = {k: v for k, v in (eff.get("models") or {}).items() if v}
    if (eff.get("runner") or {}).get("model"):
        models.setdefault("default", eff["runner"]["model"])
    return {"harness": str(eff.get("harness") or "copilot"), "models": models}


def _cost_text(row: dict) -> str:
    if row.get("cost_usd"):
        return f", ${row['cost_usd']:.2f}"
    if row.get("premium_requests"):
        return f", {row['premium_requests']:g} req"
    return ""


# ----------------------------------------------------------------------------- summary and comparison
def summarize(rows: list[dict]) -> dict:
    """Per variant: pass rate over all trials, per task passes/runs, mean cost and minutes per trial."""
    out = {}
    for v in dict.fromkeys(r["variant"] for r in rows):
        mine = [r for r in rows if r["variant"] == v]
        per_task = {}
        for r in mine:
            d = per_task.setdefault(r["task"], {"passed": 0, "runs": 0})
            d["runs"] += 1
            d["passed"] += int(bool(r["passed"]))
        costs = [r["cost_usd"] for r in mine if isinstance(r.get("cost_usd"), (int, float))]
        reqs = [r["premium_requests"] for r in mine if isinstance(r.get("premium_requests"), (int, float))]
        norm = [r["cost_usd_normalized"] for r in mine if isinstance(r.get("cost_usd_normalized"), (int, float))]
        out[v] = {"trials": len(mine), "passed": sum(1 for r in mine if r["passed"]),
                  "pass_rate": round(sum(1 for r in mine if r["passed"]) / len(mine), 3) if mine else 0.0,
                  "tasks": per_task,
                  "cost_usd_per_trial": round(sum(costs) / len(costs), 3) if costs else None,
                  "premium_requests_per_trial": round(sum(reqs) / len(reqs), 2) if reqs else None,
                  "cost_usd_normalized_per_trial": round(sum(norm) / len(norm), 3) if norm else None,
                  "minutes_per_trial": round(sum(r["minutes"] or 0 for r in mine) / len(mine), 2) if mine else None}
    return out


def noise(p1: float, n1: int, p2: float, n2: int) -> float:
    """How far apart two pass rates can be by chance alone (95%, normal approximation), as a fraction."""
    if not n1 or not n2:
        return 1.0
    p = (p1 * n1 + p2 * n2) / (n1 + n2)
    if p in (0.0, 1.0):
        return 1.0 / min(n1, n2)
    return 1.96 * math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))


def compare(a: dict, b: dict) -> dict:
    """b against a: the difference in pass rate and whether it is beyond noise."""
    diff = b["pass_rate"] - a["pass_rate"]
    margin = noise(a["pass_rate"], a["trials"], b["pass_rate"], b["trials"])
    return {"difference": round(diff, 3), "noise": round(margin, 3), "significant": abs(diff) > margin}


def report_lines(summary: dict, baseline: Optional[dict] = None) -> list[str]:
    L = []
    names = list(summary)
    tasks_all = sorted({t for s in summary.values() for t in s["tasks"]})
    L.append("| task | " + " | ".join(names) + " |")
    L.append("|---|" + "---|" * len(names))
    for t in tasks_all:
        cells = []
        for v in names:
            d = summary[v]["tasks"].get(t)
            cells.append(f"{d['passed']}/{d['runs']}" if d else "—")
        L.append(f"| {t} | " + " | ".join(cells) + " |")
    L.append("| **pass rate** | " + " | ".join(f"**{round(100 * summary[v]['pass_rate'])}%** "
                                              f"({summary[v]['passed']}/{summary[v]['trials']})" for v in names) + " |")
    L.append("| cost per trial | " + " | ".join(_money(summary[v]) for v in names) + " |")
    L.append("| minutes per trial | " + " | ".join(f"{summary[v]['minutes_per_trial']:g}" if summary[v]["minutes_per_trial"] is not None
                                                  else "—" for v in names) + " |")
    L.append("")
    if len(names) > 1:
        first = names[0]
        for v in names[1:]:
            c = compare(summary[first], summary[v])
            L.append(_verdict(f"{v} vs {first}", c))
    if baseline:
        for v in names:
            if v in baseline:
                c = compare(baseline[v], summary[v])
                L.append(_verdict(f"{v} vs the baseline", c))
    return L


def _money(s: dict) -> str:
    if s.get("cost_usd_normalized_per_trial") is not None and s.get("cost_usd_per_trial") is None:
        return f"${s['cost_usd_normalized_per_trial']:.2f} (from {s.get('premium_requests_per_trial') or 0:g} req)"
    if s.get("cost_usd_per_trial") is not None:
        return f"${s['cost_usd_per_trial']:.2f}"
    if s.get("premium_requests_per_trial") is not None:
        return f"{s['premium_requests_per_trial']:g} req"
    return "—"


def _verdict(label: str, c: dict) -> str:
    pts = round(100 * c["difference"])
    margin = round(100 * c["noise"])
    if c["significant"]:
        return f"- {label}: {pts:+d} points — beyond noise (±{margin} points at these run counts)."
    return (f"- {label}: {pts:+d} points — within noise (±{margin} points at these run counts): no evidence of a "
            "difference; add runs or tasks to tell.")


# ----------------------------------------------------------------------------- the whole eval
def run_suite(repo: Path, project_user_cfg: dict, runs: Optional[int] = None, only: Optional[list[str]] = None,
              variant_names: Optional[list[str]] = None, keep: bool = False, label: str = "",
              log=print, trial_fn=run_trial) -> dict:
    settings = suite_settings(repo)
    runs = int(runs or settings.get("runs") or DEFAULT_RUNS)
    all_tasks = tasks(repo)
    if only:
        unknown = sorted(set(only) - {t["name"] for t in all_tasks})
        if unknown:
            raise EvalError(f"no such task(s): {', '.join(unknown)}")
        all_tasks = [t for t in all_tasks if t["name"] in only]
    broken = [t for t in all_tasks if t["problems"]]
    if broken:
        raise EvalError("; ".join(f"{t['name']}: {', '.join(t['problems'])}" for t in broken))
    if not all_tasks:
        raise EvalError(f"no tasks in {EVAL_DIR}/ — `semipilot eval --new <name>` makes one")
    vs = variants(repo, variant_names)
    log(f"{len(all_tasks)} task(s) × {runs} run(s) × {len(vs)} variant(s) = {len(all_tasks) * runs * len(vs)} trial(s)")
    rows = []
    price = (project_user_cfg.get("cost") or {}).get("premium_request_usd")
    price = float(price) if isinstance(price, (int, float)) and price > 0 else None
    setups = {v["name"]: variant_setup(project_user_cfg, v) for v in vs}
    for v in vs:
        for t in all_tasks:
            for n in range(1, runs + 1):
                row = trial_fn(t, v, project_user_cfg, n, keep=keep, log=log)
                row["harness"] = setups[v["name"]]["harness"]
                row["cost_usd_normalized"] = normalized_cost(row, price)
                rows.append(row)
    now = dt.datetime.now(dt.timezone.utc)
    result = {"at": now.isoformat(timespec="seconds"), "label": label, "runs": runs,
              "harness": str(project_user_cfg.get("harness") or "copilot"),
              "variants": setups, "premium_request_usd": price,
              "commit": (_git(repo, "rev-parse", "--short", "HEAD").stdout or "").strip(),
              "summary": summarize(rows), "trials": rows}
    out_dir = eval_dir(repo) / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    name = now.strftime("%Y%m%d-%H%M%S") + (f"-{slug(label)}" if label else "") + ".json"
    path = out_dir / name
    path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    result["path"] = str(path)
    return result


def latest_result(repo: Path, exclude: Optional[str] = None) -> Optional[Path]:
    d = eval_dir(repo) / "results"
    files = sorted(p for p in d.glob("*.json") if str(p) != exclude) if d.is_dir() else []
    return files[-1] if files else None


# ----------------------------------------------------------------------------- tasks from archived changes
HIDDEN_PROMPT = "hidden-test-writer"


def _merged_diff(repo: Path, base: str, head: str) -> str:
    r = _git(repo, "diff", base, head, "--", ".", ":(exclude)openspec", ":(exclude).semipilot", ":(exclude)harness-evals")
    return r.stdout if r.returncode == 0 else ""


def _worktree(repo: Path, ref: str, dest: Path) -> Path:
    r = subprocess.run(["git", "clone", "-q", "--no-checkout", str(repo), str(dest)], capture_output=True, text=True)
    if r.returncode != 0:
        raise EvalError(f"git clone for the gate failed: {r.stderr.strip()[-300:]}")
    r = _git(dest, "checkout", "-q", ref)
    if r.returncode != 0:
        raise EvalError(f"no commit {ref} to check the hidden test against")
    return dest


def gate_hidden_test(repo: Path, files: dict, command: str, base: str, merged: str, setup: Optional[list] = None,
                     timeout: int = 900) -> tuple[bool, str]:
    """The mechanical gate: the hidden test must PASS on the merged code and FAIL on the base commit. A test that
    passes on both proves nothing; one that fails on both is broken. Returns (kept, why)."""
    work = Path(tempfile.mkdtemp(prefix="semipilot-hidden-gate-"))
    try:
        results = {}
        for label, ref in (("merged", merged), ("base", base)):
            code = _worktree(repo, ref, work / label)
            for rel, content in files.items():
                p = code / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
            for cmd in setup or []:
                subprocess.run(str(cmd), shell=True, cwd=code, capture_output=True, text=True, timeout=timeout)
            try:
                r = subprocess.run(command, shell=True, cwd=code, capture_output=True, text=True, timeout=timeout)
                results[label] = (r.returncode, "\n".join((r.stdout + r.stderr).strip().splitlines()[-6:]))
            except subprocess.TimeoutExpired:
                results[label] = (124, f"timed out after {timeout}s")
        m_ok, b_ok = results["merged"][0] == 0, results["base"][0] == 0
        if m_ok and not b_ok:
            return True, "passes on the merged code, fails on the base commit"
        if not m_ok:
            return False, f"fails on the merged code: {results['merged'][1]}"
        return False, "passes on the base commit too — it does not test what the change added"
    finally:
        shutil.rmtree(work, ignore_errors=True)


def write_hidden_test(repo: Path, cfg: dict, change, base: str, merged: str, locked: list[str], log=print) -> dict:
    """One call to an independent agent — fresh process, by default a different model than the implementer's —
    that writes an acceptance test from the spec deltas and the merged diff, without seeing the loop's tests.
    Returns {"files": {path: content}, "command": str, "model": str|None}."""
    from .orchestrator import render_prompt
    from .runner import Runner


    ev = (cfg.get("evals") or {}).get("hidden_test") or {}
    run_cfg = copy.deepcopy(cfg)
    impl_model = (cfg.get("models") or {}).get("implementer") or (cfg.get("runner") or {}).get("model")
    model = ev.get("model") or (cfg.get("models") or {}).get("reviewer") or None
    if ev.get("harness"):
        run_cfg["harness"] = ev["harness"]
    run_cfg.setdefault("models", {})["reviewer"] = model
    if model is None or model == impl_model:
        log("  note: the hidden-test writer uses the same model as the implementer — set "
            "`evals.hidden_test.model` (or .harness) for an independent one")
    work = Path(tempfile.mkdtemp(prefix="semipilot-hidden-"))
    try:
        code = _worktree(repo, merged, work / "code")
        brief = work / "brief"
        brief.mkdir()
        (brief / "merged.diff").write_text(_merged_diff(repo, base, merged), encoding="utf-8")
        _copy_tree(change.dir / "specs", brief / "specs")
        shutil.copy2(change.dir / "proposal.md", brief / "proposal.md")
        test_patterns = (cfg.get("tests") or {}).get("patterns") or []
        prompt = render_prompt(HIDDEN_PROMPT, None, brief=str(brief), change=change.id,
                               patterns=", ".join(test_patterns) or "(the project's test conventions)",
                               locked="\n".join(f"- {f}" for f in locked) or "- (none recorded)",
                               checks=json.dumps(cfg.get("checks") or [], indent=2))
        runner = Runner(run_cfg, work / "logs", cwd=code)
        res = runner.run("reviewer", prompt, "hidden-test-writer")
        out = Runner.extract_json(res.text) or {}
        files = {}
        for rel in out.get("files") or []:
            p = (code / rel).resolve()
            if not str(p).startswith(str(code.resolve())) or not p.is_file():
                continue
            if rel in locked:
                continue  # never the loop's own locked tests (that would be circular)
            files[rel] = p.read_text(encoding="utf-8")
        locked_texts = set()
        for f in locked:
            lp = repo / f
            if lp.is_file():
                locked_texts.add(lp.read_text(encoding="utf-8", errors="ignore").strip())
        files = {k: v for k, v in files.items() if v.strip() not in locked_texts}
        return {"files": files, "command": str(out.get("command") or "").strip(), "model": model}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def from_change(repo: Path, cfg: dict, change_id: str, hidden: bool = True, force: bool = False, log=print,
                writer=write_hidden_test, gate=gate_hidden_test, copy: bool = True) -> dict:
    """`semipilot eval --from-change <id>`: an eval task from data that already exists — the archived change is the
    loop's input, the run's base commit is `source.ref` (for a change built interactively: the base `semipilot verify`
    recorded), the answered questions are copied — plus a hidden acceptance test kept only when it passes on the
    merged code and fails on the base commit (else the task is a `draft`)."""
    from . import openspec as osm
    from .changes import run_checkpoint

    c = osm.find(repo, change_id)
    if not c:
        raise EvalError(f"no OpenSpec change '{change_id}' (active or archived)")
    cp = run_checkpoint(c)
    ver = c.verification() or {}
    if cp and cp.get("base_commit"):
        base = cp["base_commit"]
        known_tests = sorted(cp.get("tests") or (cp.get("test_lock") or {}).keys())
    elif ver.get("base_commit"):  # built interactively: `semipilot verify` recorded the base and the tests it ran
        base = ver["base_commit"]
        known_tests = sorted({f for fs in (ver.get("check_refs") or {}).values() for f in fs
                              if isinstance(f, str) and not f.startswith("(check:")})
    else:
        raise EvalError(f"'{change_id}' has no semipilot run checkpoint and no verification with a base commit: "
                        "nothing to replay")
    merged = (_git(repo, "rev-parse", "HEAD").stdout or "").strip()
    name = slug(change_id)
    d = eval_dir(repo) / name
    if d.exists():
        if not force:
            raise EvalError(f"{d.relative_to(repo)} exists already (--force replaces it)")
        shutil.rmtree(d)
    d.mkdir(parents=True)
    if copy:  # `copy=False`: an archived change is in the project already, and the task names it
        _copy_tree(c.dir, d / "change")
        for f in (d / "change" / "semipilot").glob("*"):
            if f.name not in ("approval.json", "open-questions.md"):
                f.unlink() if f.is_file() else shutil.rmtree(f)
    if (c.sp_dir / "open-questions.md").exists():
        shutil.copy2(c.sp_dir / "open-questions.md", d / "open-questions.md")
    try:
        root = Path(_git(repo, "rev-parse", "--show-toplevel").stdout.strip())
        rel_root = os.path.relpath(root, d)
    except (ValueError, OSError):
        rel_root = "../.."
    status, reason, accept = "draft", "no hidden acceptance test yet", []
    model = None
    if hidden:
        try:
            out = writer(repo, cfg, c, base, merged, [f for f in known_tests if isinstance(f, str)], log=log)
        except Exception as e:  # noqa: BLE001 — the skeleton is still useful without the hidden test
            out, reason = {"files": {}, "command": ""}, f"the hidden-test writer failed: {e}"
        model = out.get("model")
        if out.get("files") and out.get("command"):
            kept, why = gate(repo, out["files"], out["command"], base, merged)
            if kept:
                for rel, content in out["files"].items():
                    p = d / "hidden" / rel
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(content, encoding="utf-8")
                status, reason, accept = "ready", "", [out["command"]]
                log(f"  hidden test: kept — {why}")
            else:
                reason = f"hidden test rejected by the gate: {why}"
                drafts = d / "hidden-draft"
                for rel, content in out["files"].items():
                    p = drafts / rel
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(content, encoding="utf-8")
                accept = [out["command"]]
                log(f"  hidden test: {reason} (kept in hidden-draft/ for you to finish)")
        elif hidden and reason == "no hidden acceptance test yet":
            reason = "the hidden-test writer returned no test files and command"
    task = {"description": f"{name}: {c.title()} (from OpenSpec change {change_id})",
            **({} if copy else {"change": os.path.relpath(c.dir, repo)}),
            "source": {"git": rel_root, "ref": base}, "setup": [],
            "config": {"openspec": {"validate": False}}, "accept": accept or ["echo 'add the hidden acceptance command'; exit 1"],
            "timeout_minutes": 60, "from_change": {"id": change_id, "merged": merged, "base": base,
                                                   "hidden_test_model": model}}
    if status == "draft":
        task["status"], task["draft_reason"] = "draft", reason
    (d / "task.yaml").write_text("# Made by `semipilot eval --from-change` (docs/evals.md).\n"
                                 + yaml.safe_dump(task, sort_keys=False), encoding="utf-8")
    return {"dir": d, "status": status, "reason": reason}
