"""`semipilot eval` — harness evals: does a change to the setup (instructions, skills, hooks, roles, models, the
knowledge layer) make the loop better or worse at real work?

These test the coding setup, not a product. Each task is a piece of past work with a known good outcome:

    harness-evals/
      evals.yaml                  optional: runs per task (default 3), the default variants
      <task>/
        task.yaml                 description, where the code comes from, setup, the acceptance commands
        requirements.md           approved requirements with tagged criteria — what the loop gets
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
REQUIREMENTS_TEMPLATE = """---
feature: {name}
status: approved
risk: low
---
# Requirement: {name}

What was asked for in the original task, written as you would hand it to the loop.

## Acceptance criteria
- the behaviour that proves it works [check: test_{slug}]
"""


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
        if not (d / "requirements.md").exists():
            problems.append("no requirements.md")
        elif "status: approved" not in (d / "requirements.md").read_text(encoding="utf-8"):
            problems.append("requirements.md is not `status: approved`")
        src = t.get("source", "repo")
        if src == "repo" and not (d / "repo").is_dir():
            problems.append("no repo/ folder (or set `source: {git: ..., ref: ...}`)")
        if not t.get("accept"):
            problems.append("no `accept` commands: nothing would decide pass or fail")
        out.append({"name": d.name, "dir": d, "task": t, "problems": problems})
    return out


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
    (d / "requirements.md").write_text(REQUIREMENTS_TEMPLATE.format(name=slug(name), slug=slug(name).replace("-", "_")),
                                       encoding="utf-8")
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
    feat = sp / "features" / slug(task["name"])
    feat.mkdir(parents=True, exist_ok=True)
    (sp / "config.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    (sp / ".gitignore").write_text("runs/\nlast-run\n", encoding="utf-8")
    shutil.copy2(tdir / "requirements.md", feat / "requirements.md")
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
        progress = code / ".semipilot" / "features" / slug(task["name"]) / "implementation-progress.json"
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
        out[v] = {"trials": len(mine), "passed": sum(1 for r in mine if r["passed"]),
                  "pass_rate": round(sum(1 for r in mine if r["passed"]) / len(mine), 3) if mine else 0.0,
                  "tasks": per_task,
                  "cost_usd_per_trial": round(sum(costs) / len(costs), 3) if costs else None,
                  "premium_requests_per_trial": round(sum(reqs) / len(reqs), 2) if reqs else None,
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
    for v in vs:
        for t in all_tasks:
            for n in range(1, runs + 1):
                rows.append(trial_fn(t, v, project_user_cfg, n, keep=keep, log=log))
    now = dt.datetime.now(dt.timezone.utc)
    result = {"at": now.isoformat(timespec="seconds"), "label": label, "runs": runs,
              "harness": str(project_user_cfg.get("harness") or "copilot"),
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
