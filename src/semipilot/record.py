"""What stays in the project of a finished build: one short `record.json` per change.

While a change is built, its `semipilot/` folder holds the checkpoint, the plan and the report, committed on the branch, so that
the build can go on after an interruption. When the change is archived nobody needs them any more: 1,600 lines of a request of
4,600 were these files (0.9.8). They move to `.semipilot/runs/<run>/` on the computer that built it, out of git, and the
numbers `semipilot metrics` and `semipilot eval` read stay as `record.json`.

Changes archived by an older version keep their files: `read` understands both.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Optional

RECORD_FILE = "record.json"
PROGRESS_FILE = "implementation-progress.json"
WORKING_FILES = (PROGRESS_FILE, "plan.json", "implementation-plan.md", "report.md", "rejection-log.md")


def dump(data: dict) -> str:
    """JSON that is short in a diff: one line per key, and one per entry of a list of objects."""
    def value(v) -> str:
        if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
            return "[\n" + ",\n".join("    " + json.dumps(x) for x in v) + "\n  ]"
        return json.dumps(v)
    return "{\n" + ",\n".join(f"  {json.dumps(k)}: {value(v)}" for k, v in data.items()) + "\n}\n" if data else "{}\n"


def _load(path: Path) -> Optional[dict]:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def read(sp_dir: Path) -> Optional[dict]:
    """How a change was built: the checkpoint while it is there, else the record. Both have the same keys."""
    return _load(Path(sp_dir) / PROGRESS_FILE) or _load(Path(sp_dir) / RECORD_FILE)


def make(p: dict, plan: Optional[dict], cfg: dict, tests: list[str]) -> dict:
    """The part of a checkpoint that is worth keeping, under the checkpoint's own names."""
    from . import categories, metrics
    planned = {t["id"]: t for t in (plan or {}).get("tasks", [])}
    budget, review = p.get("budget") or {}, p.get("review") or {}
    out = {k: p.get(k) for k in ("feature", "run_id", "branch", "base_branch", "started_at", "base_commit", "stop_reason",
                                 "final_checks_passed", "plan_accepted_at", "replans")}
    out["risk"] = {k: v for k, v in (p.get("risk") or {}).items() if k in ("declared", "effective", "escalated_by")}
    out["plan_approval"] = p.get("plan_approval") or {}
    out["plan_from"] = (p.get("openspec") or {}).get("plan_from") or "planner"
    out["drift"] = metrics.drift(p.get("warnings"))
    out["critique"] = [{"round": c.get("round"), "verdicts": [{"critic": v.get("critic"), "verdict": v.get("verdict")}
                                                              for v in c.get("verdicts", [])]} for c in p.get("critique") or []]
    out["tasks"] = [{**{k: t.get(k) for k in ("id", "title", "status", "attempts", "commit", "diff")},
                     **({"category": categories.of(planned[t["id"]], cfg)} if t.get("id") in planned else {})} for t in p.get("tasks") or []]
    out["test_repairs"] = p.get("test_repairs") or []
    out["final_repair"] = p.get("final_repair") or {}
    out["review"] = {"verdict": review.get("verdict"), "findings": [{"severity": f.get("severity")} for f in review.get("findings") or []]} \
        if review else {}
    out["budget"] = {k: budget[k] for k in ("cost_usd", "cost_by_role", "elapsed_min", "iterations_used") if budget.get(k)}
    total = ((budget.get("usage") or {}).get("total")) or {}
    if total:
        out["budget"]["usage"] = {"total": total}
    out["tests"] = tests
    if p.get("mr"):
        out["mr"] = p["mr"]
    return {k: v for k, v in out.items() if v not in (None, {}, [])}


def finish(repo: Path, cfg: dict, sp_dir: Path) -> bool:
    """Replace the working files of a finished build by its record. False when there is nothing to do."""
    from .config import Layout
    from .orchestrator import Git
    sp_dir, repo = Path(sp_dir), Path(repo)
    p = _load(sp_dir / PROGRESS_FILE)
    if not p or not p.get("tasks"):
        return False
    tests, at = [], p.get("tests_commit")
    if at:
        tests = Git(repo).run("diff", "--name-only", "--relative", f"{at}~1", at, check=False).splitlines()
        tests = [f for f in tests if f in (p.get("test_lock") or {})]
    text = dump(make(p, _load(sp_dir / "plan.json"), cfg, tests))
    keep = Layout(repo).runs / str(p.get("run_id") or "finished")
    keep.mkdir(parents=True, exist_ok=True)
    for name in WORKING_FILES:
        f = sp_dir / name
        if f.exists():
            shutil.copy(f, keep / name)
            f.unlink()
    decisions = sp_dir / "decisions.md"
    if decisions.exists() and "\n## " not in decisions.read_text(encoding="utf-8"):
        decisions.unlink()  # no assumption was made: only its heading
    (sp_dir / RECORD_FILE).write_text(text, encoding="utf-8")
    return True


def report(repo: Path, sp_dir: Path) -> Optional[Path]:
    """The report of a finished build, when it was built on this computer."""
    from .config import Layout
    f = Layout(repo).runs / str((read(sp_dir) or {}).get("run_id") or "-") / "report.md"
    return f if f.exists() else None
