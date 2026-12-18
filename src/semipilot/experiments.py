"""`semipilot eval` without options: which parts of semiPilot earn their cost, in words a person can act on.

Two kinds of evidence:

  free     what the logs already say: cost per part (.semipilot/runs/*/calls.jsonl), what the spec critic rejected
           (git history of critique.md), what the code reviewer found (implementation-progress.json).
  paid     an experiment: finished features are built again in temporary copies, once as now and once with one part
           changed, and hidden tests decide pass or fail (evals.py). Only parts that change what gets built can be
           measured that way.

`semipilot eval` lists both with a cost estimate; `semipilot eval <experiment>` prepares what is missing (one agent call
per feature for its hidden test), asks, and runs it.
"""
from __future__ import annotations

import json
import re
import statistics
import subprocess
from pathlib import Path
from typing import Callable, Optional

from . import evals
from . import openspec as osm

MIN_TASKS = 3
CATEGORY_MIN = 10          # fewer, and only a dramatic difference shows
DEFAULT_RUNS = 2       # per feature and setup: a first look. 3+ to confirm
HIDDEN_TEST_USD = 0.6  # writing one hidden test, list prices
UNKNOWN_BUILD_USD = 4.0

EXPERIMENTS = [
    {"id": "planner-sonnet", "part": "Planner", "roles": ["planner"],
     "question": "Does a cheaper planner (Sonnet instead of Opus) plan as well?",
     "config": {"models": {"planner": "sonnet"}}},
    {"id": "no-plan-critics", "part": "Plan critics", "roles": ["plan-fidelity-critic", "plan-critic"],
     "question": "Do the plan critics make builds succeed more often, or only cost?",
     "config": {"plan_critics": {"low": [], "medium": [], "high": []}}},
    {"id": "no-knowledge-layer", "part": "Knowledge layer (docs/cards)", "roles": [], "needs_cards": True,
     "question": "Do the knowledge cards help the agents, or only add reading?",
     "config": {"knowledge_layer": {"mode": "off"}}},
    {"id": "implementer-opus", "part": "Coder", "roles": ["implementer", "test-writer", "test-fixer"],
     "question": "Would the stronger model (Opus) for the code pass more often, and what would it cost?",
     "config": {"models": {"implementer": "opus", "test-writer": "opus", "test-fixer": "opus"}}},
]

GROUPS = [("Scoping and questions", ["scoper"]), ("Writing the specs", ["drafter"]), ("Spec critic", ["gate-critic"]),
          ("Planner", ["planner"]), ("Plan critics", ["plan-fidelity-critic", "plan-critic"]),
          ("Tests and code", ["test-writer", "implementer", "test-fixer", "builder"]), ("Code reviewer", ["reviewer"])]

NOT_REPLAYABLE = {
    "Spec critic": "a replay starts from specs that are already approved, so it cannot show what the critic prevents. "
                   "Judge it by what it rejected, and whether that would have been built wrong",
    "Code reviewer": "it only reports, it changes nothing a replay measures. Judge it by whether its findings were real",
    "Scoping and questions": "a replay has no person to ask. Judge it by whether its questions changed the result",
    "Writing the specs": "a replay builds from the specs it wrote; without them there is nothing to build",
}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True).stdout


# ------------------------------------------------------------------------------------------ free evidence
def costs(repo: Path) -> dict:
    """Per group: calls and dollars at list prices, from every call semiPilot made here."""
    rows = []
    for f in sorted((Path(repo) / ".semipilot" / "runs").glob("*/calls.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    out = {}
    for name, roles in GROUPS:
        mine = [r for r in rows if r.get("role") in roles]
        out[name] = {"calls": len(mine), "usd": round(sum(float(r.get("cost_usd") or 0) for r in mine), 2)}
    return out


def _calls(repo: Path) -> list[tuple[str, dict]]:
    out = []
    for f in sorted((Path(repo) / ".semipilot" / "runs").glob("*/calls.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                out.append((f.parent.name, json.loads(line)))
            except ValueError:
                continue
    return out


def per_feature(repo: Path) -> list[dict]:
    """What every stage cost: recorded since 0.8 (`cost` in its stage.json), else added up from the logs. Calls made before the
    build (questions, specs, spec critic) are matched to a stage by time, the rest by the change's name."""
    import datetime as dt
    stages = []
    for f in (Path(repo) / ".semipilot" / "stages").glob("*/stage.json"):
        try:
            d = json.JSONDecoder().raw_decode(f.read_text(encoding="utf-8"))[0]
            at = dt.datetime.fromisoformat(str(d.get("created"))).timestamp()
        except (ValueError, OSError, TypeError):
            continue
        stages.append({"title": d.get("title") or f.parent.name, "at": at, "ids": [c["id"] for c in d.get("changes", [])],
                       "recorded": d.get("cost"), "minutes": d.get("minutes"), "status": d.get("status"),
                       "risk": max((c.get("risk", "low") for c in d.get("changes", [])), key=["low", "medium", "high"].index, default="low")})
    stages.sort(key=lambda s: s["at"])
    sums = [0.0] * len(stages)
    for folder, r in _calls(repo):
        i = next((i for i, s in enumerate(stages) if any(folder == x or folder.startswith(f"{x}-") or folder.startswith(f"critique-{x}-")
                                                          for x in s["ids"])), None)
        if i is None and folder.startswith("stage-"):
            i = max((i for i, s in enumerate(stages) if s["at"] <= float(r.get("at") or 0)), default=None)
        if i is not None:
            sums[i] += float(r.get("cost_usd") or 0)
    return [{"title": s["title"], "risk": s["risk"], "minutes": s["minutes"], "status": s["status"],
             "usd": round(float(s["recorded"]), 2) if s["recorded"] else round(sums[i], 2), "estimated": not s["recorded"]}
            for i, s in enumerate(stages)]


def by_category(repo: Path, cfg: dict) -> dict:
    """Every finished piece of work by kind (categories.py): tasks of full builds, and light builds as one piece each.
    Attempts and cost come from the logs; `stronger` = it needed the stronger model (an escalation)."""
    from . import categories
    calls: dict = {}
    for folder, r in _calls(repo):
        calls.setdefault(folder, []).append(r)
    rows = []
    for d in sorted((Path(repo) / osm.CHANGES_DIR).glob("**/semipilot")):
        cid = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", d.parent.name)
        mine = [r for f, rs in calls.items() if f == cid or f.startswith(f"{cid}-") for r in rs]
        plan, prog, ver = d / "plan.json", d / "implementation-progress.json", d / "verification.json"
        if plan.exists() and prog.exists():
            done = {t["id"]: t for t in json.loads(prog.read_text(encoding="utf-8")).get("tasks", [])}
            for t in json.loads(plan.read_text(encoding="utf-8")).get("tasks", []):
                p = done.get(t["id"]) or {}
                if p.get("status") != "done":
                    continue
                own = [r for r in mine if str(r.get("label", "")).startswith(f"{t['id']}-")]
                rows.append({"category": categories.of(t, cfg), "attempts": int(p.get("attempts") or 1),
                             "stronger": any("opus" in str(r.get("model")) and r.get("role") == "implementer" for r in own),
                             "usd": sum(float(r.get("cost_usd") or 0) for r in own), "light": False})
        elif ver.exists():
            v = json.loads(ver.read_text(encoding="utf-8"))
            own = [r for r in mine if r.get("role") == "builder"]
            files = v.get("changed_files") if isinstance(v.get("changed_files"), list) else []
            files = [f for f in files if not f.startswith(("openspec/", "docs/cards/", ".semipilot/", "harness-evals/"))]
            rows.append({"category": categories.by_files(files, cfg, (cfg.get("tests") or {}).get("patterns") or []) or "other",
                         "attempts": max(1, len(own)), "stronger": False, "usd": sum(float(r.get("cost_usd") or 0) for r in own),
                         "light": True})
    table = {}
    for r in rows:
        k = r["category"] if not r["category"].startswith("other:") else "other"
        e = table.setdefault(k, {"pieces": 0, "first_try": 0, "stronger": 0, "usd": 0.0, "light": 0})
        e["pieces"] += 1
        e["first_try"] += r["attempts"] == 1 and not r["stronger"]
        e["stronger"] += r["stronger"]
        e["usd"] += r["usd"]
        e["light"] += r["light"]
    return {"table": table, "suggest": categories.suggestions([r["category"] for r in rows])}


def critic_record(repo: Path) -> dict:
    """What the spec critic decided over the project's history (every verdict that was ever committed)."""
    log = _git(repo, "log", "--all", "-p", "--format=", "--", "*critique.md")
    verdicts = re.findall(r"^\+### SPEC-CRITIC: ([A-Z]+)", log, re.MULTILINE)
    return {"approved": verdicts.count("APPROVED"), "rejected": verdicts.count("REJECTED")}


def reviewer_record(repo: Path) -> dict:
    found = {"runs": 0, "blocker": 0, "major": 0, "minor": 0}
    for f in (Path(repo) / osm.CHANGES_DIR).glob("**/semipilot/implementation-progress.json"):
        rv = (json.loads(f.read_text(encoding="utf-8")).get("review") or {})
        if rv:
            found["runs"] += 1
            for x in rv.get("findings", []):
                if x.get("severity") in found:
                    found[x["severity"]] += 1
    return found


# ------------------------------------------------------------------------------------------ paid evidence
def features(repo: Path) -> list[dict]:
    """Finished features that can be built again: archived, with the commit they started from."""
    root = Path(repo) / osm.CHANGES_DIR / osm.ARCHIVE
    out = []
    for d in sorted(root.iterdir()) if root.is_dir() else []:
        cid = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", d.name)
        prog, ver = d / "semipilot" / "implementation-progress.json", d / "semipilot" / "verification.json"
        p = json.loads(prog.read_text(encoding="utf-8")) if prog.exists() else {}
        v = json.loads(ver.read_text(encoding="utf-8")) if ver.exists() else {}
        if not (p.get("base_commit") or v.get("base_commit")):
            continue
        t = evals.load_yaml(evals.eval_dir(repo) / cid / "task.yaml")
        ready = bool(t.get("accept")) and str(t.get("status") or "").lower() != "draft"
        cost = ((p.get("budget") or {}).get("cost_usd")) if p else None
        out.append({"id": cid, "full": bool(p), "ready": ready, "cost": float(cost) if cost else None})
    return out


def estimate(feats: list[dict], runs: int) -> dict:
    known = [f["cost"] for f in feats if f["cost"]]
    typical = statistics.median(known) if known else UNKNOWN_BUILD_USD
    builds = sum(f["cost"] or typical for f in feats)
    prep = HIDDEN_TEST_USD * sum(not f["ready"] for f in feats)
    trials = len(feats) * runs
    return {"usd": round(2 * runs * builds + prep, 2), "builds": 2 * trials, "prep_calls": sum(not f["ready"] for f in feats),
            "shows": round(100 * evals.noise(0.8, trials, 0.8, trials)) if trials else 100}


def advice(repo: Path, cfg: dict, runs: int = DEFAULT_RUNS) -> dict:
    feats = features(repo)
    cards = (Path(repo) / "docs" / "cards").is_dir() and any((Path(repo) / "docs" / "cards").glob("*.md"))
    exps = []
    for e in EXPERIMENTS:
        why_not = "" if not e.get("needs_cards") or cards else "this project has no knowledge cards"
        if not why_not and len(feats) < MIN_TASKS:
            why_not = f"{len(feats)} finished feature{'s' if len(feats) != 1 else ''}; {MIN_TASKS - len(feats)} more and it can run"
        exps.append({**{k: e[k] for k in ("id", "part", "question")}, "possible": not why_not, "why_not": why_not,
                     **estimate(feats, runs)})
    return {"features": feats, "per_feature": per_feature(repo), "by_category": by_category(repo, cfg), "costs": costs(repo), "spec_critic": critic_record(repo), "reviewer": reviewer_record(repo),
            "experiments": exps, "runs": runs}


def light(e: dict) -> str:
    return f" ({e['light']} light)" if e["light"] else ""


def lines(a: dict) -> list[str]:
    c, total = a["costs"], sum(x["usd"] for x in a["costs"].values()) or 1
    L = []
    if a.get("per_feature"):
        L += ["## What each feature cost (list prices)", "", "| Feature | Risk | Cost | Minutes building |", "|---|---|---|---|"]
        L += [f"| {f['title']}{'' if f['status'] in ('open', 'merged', 'done') else ' (still running)'} | {f['risk']} | ${f['usd']:.2f}{'*' if f['estimated'] else ''} | "
              f"{'' if f['minutes'] is None else round(float(f['minutes']))} |" for f in a["per_feature"]]
        if any(f["estimated"] for f in a["per_feature"]):
            L.append("\n\\* added up from the logs: built before semiPilot recorded it, so a call may be missing or counted elsewhere.")
        L.append("\nThe cost of the chat itself is not in these numbers.\n")
    bc = a.get("by_category") or {}
    if bc.get("table"):
        L += ["## By kind of work (the coder's part)", "", "| Kind | Pieces | Passed first try | Needed the stronger model | Avg cost |",
              "|---|---|---|---|---|"]
        for k, e in sorted(bc["table"].items(), key=lambda x: -x[1]["pieces"]):
            L.append(f"| {k} | {e['pieces']}{light(e)} | "
                     f"{round(100 * e['first_try'] / e['pieces'])}% | {e['stronger']} | ${e['usd'] / e['pieces']:.2f} |")
        L.append(f"\nA kind needs about {CATEGORY_MIN} pieces before it says anything. One that almost always passes first try and never "
                 "needs the stronger model is a candidate for a cheaper one.")
        for name, n in bc.get("suggest") or []:
            L.append(f"- The planner called {n} tasks `other: {name}`. To count them as their own kind, add `{name}` to `task_categories`.")
        L.append("")
    L += ["## What each part of semiPilot cost here (list prices)", "", "| Part | Calls | Cost | Share |", "|---|---|---|---|"]
    L += [f"| {k} | {v['calls']} | ${v['usd']:.2f} | {round(100 * v['usd'] / total)}% |" for k, v in c.items() if v["calls"]]
    sc, rv = a["spec_critic"], a["reviewer"]
    L += ["", "## What the logs already say (free)", "",
          f"- **Spec critic:** {sc['approved']} approved, {sc['rejected']} rejected. Every rejection is worth a look: would that have "
          "been built wrong? That is its whole value, and no replay can measure it.",
          f"- **Code reviewer:** {rv['runs']} reviews, {rv['blocker']} blockers, {rv['major']} major, {rv['minor']} minor findings. "
          "Were they real? Then it earns its cost.",
          "- **Scoper, drafter:** without them there is nothing to build. The question is only how much they read and ask."]
    feats = a["features"]
    L += ["", f"## Experiments you can run (paid): {len(feats)} finished feature{'s' if len(feats) != 1 else ''} to rebuild", ""]
    for e in a["experiments"]:
        if e["possible"]:
            L.append(f"- **`semipilot eval {e['id']}`**: {e['question']} About ${e['usd']:.0f} at list prices ({e['builds']} builds, "
                     f"{a['runs']} per feature and setup), and it shows a difference of {e['shows']} points or more.")
        else:
            L.append(f"- *{e['id']}*: {e['question']} Not yet: {e['why_not']}.")
    L += ["", "A first look is 2 runs. A difference smaller than the one named can be chance: then run it again with `--runs 4`. "
          "On a Claude subscription the cost is usage of your limits, not a bill."]
    return L


# ------------------------------------------------------------------------------------------ running one
def run(repo: Path, cfg: dict, exp_id: str, runs: int = DEFAULT_RUNS, confirm: Callable[[str], bool] = lambda _: False,
        log: Callable = print) -> Optional[dict]:
    e = next((x for x in EXPERIMENTS if x["id"] == exp_id), None)
    if not e:
        raise evals.EvalError(f"no experiment {exp_id!r}: " + ", ".join(x["id"] for x in EXPERIMENTS))
    a = advice(repo, cfg, runs)
    mine = next(x for x in a["experiments"] if x["id"] == exp_id)
    if not mine["possible"]:
        raise evals.EvalError(f"{exp_id} cannot run yet: {mine['why_not']}")
    if not confirm(f"{e['question']}\n{mine['builds']} builds and {mine['prep_calls']} hidden test(s) to write, about "
                   f"${mine['usd']:.0f} at list prices, a few hours. Your project is not touched. Start?"):
        return None
    ready = []
    for f in a["features"]:
        if not f["ready"]:
            log(f"Writing the hidden test for {f['id']}…")
            try:
                r = evals.from_change(repo, cfg, f["id"], hidden=True, force=True, log=lambda *_: None, copy=False)
            except evals.EvalError as err:
                log(f"  left out: {err}")
                continue
            if r["status"] != "ready":
                log(f"  left out: {r['reason']}")
                continue
            t = evals.eval_dir(repo) / f["id"] / "task.yaml"
            task = evals.load_yaml(t)
            if (Path(repo) / "package.json").exists() and not task.get("setup"):
                task["setup"] = ["npm ci"]
                from ._yaml import yaml
                t.write_text(yaml.safe_dump(task, sort_keys=False), encoding="utf-8")
        ready.append(f["id"])
    if len(ready) < MIN_TASKS:
        raise evals.EvalError(f"only {len(ready)} feature(s) have a working hidden test: too few to tell anything")
    vdir = evals.eval_dir(repo) / "variants" / exp_id
    vdir.mkdir(parents=True, exist_ok=True)
    from ._yaml import yaml
    (vdir / "config.yaml").write_text(yaml.safe_dump(e["config"], sort_keys=False), encoding="utf-8")
    res = evals.run_suite(repo, cfg.get("_user") or {}, runs=runs, only=ready, variant_names=["base", exp_id], label=exp_id, log=log)
    res["verdict"] = verdict(e, res["summary"])
    return res


def verdict(e: dict, s: dict) -> str:
    base, new = s["base"], s[e["id"]]
    c = evals.compare(base, new)
    bc, nc = base.get("cost_usd_per_trial"), new.get("cost_usd_per_trial")
    money = f" Cost per build: ${bc:.2f} now, ${nc:.2f} with the change." if bc is not None and nc is not None else ""
    if c["significant"] and c["difference"] < 0:
        return f"Don't make this change: {round(-100 * c['difference'])} points fewer builds passed with it.{money}"
    if c["significant"]:
        return f"The change is better: {round(100 * c['difference'])} points more builds passed.{money}"
    if bc is not None and nc is not None and nc < bc:
        return (f"No difference in quality that these runs can see (±{round(100 * c['noise'])} points), and it is cheaper.{money} "
                "Worth confirming with more runs before you switch.")
    return f"No difference that these runs can see (±{round(100 * c['noise'])} points).{money}"
