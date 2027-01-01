"""One line per feature: how the loop did, taken from facts the orchestrator recorded (no extra bookkeeping).

    semipilot metrics            the table, newest feature first
    semipilot metrics --write    the same table into .semipilot/metrics.md

The numbers come from each feature's checkpoint (`implementation-progress.json`) while it is built, and from its `record.json`
once it is archived (record.py). The table is generated, never appended to, so two branches
never conflict over it; run it on the base branch to see every merged feature.

| Column | From |
|---|---|
| first pass | completed; critics accepted the first plan; nobody sent the plan back; every task passed on its first attempt; final checks passed; the reviewer agent did not ask for changes |
| rework | implementer attempts beyond the first, summed over tasks, plus plans sent back by a person |
| drift | diff against the plan: `major` = an attempt was reverted for leaving its files, `minor` = files outside the plan within the tolerance, else `none` |
| plan → MR | hours from the plan's approval (by a person, else by the critics) to `semipilot mr` |
| rejected by | critic rounds that rejected the plan · plans a person sent back · tasks blocked |

Changes built interactively (`Delivery: interactive`, proven by `semipilot verify`) get a row too, with status
`interactive` (or `interactive (late)` when the mode was declared after the build) and `—` in the loop's columns.
The summary line counts them as a share of delivered changes: if that share creeps up for medium-risk work, the
escape hatch has become the default.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Optional

from .config import Layout

COLUMNS = ("feature", "date", "risk", "status", "tasks", "first pass", "rework", "drift", "plan → MR",
           "rejected by (critics · you · blocked)", "review", "cost")


def _time(value) -> Optional[dt.datetime]:
    try:
        t = dt.datetime.fromisoformat(str(value))
        return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def drift(warnings: list) -> str:
    text = "\n".join(str(w) for w in warnings or [])
    if "scope violation" in text:
        return "major"
    if "outside scope" in text:
        return "minor"
    return "none"


def feature_row(p: dict) -> dict:
    """The metrics of one feature from its checkpoint (a dict as saved)."""
    tasks = p.get("tasks") or []
    done = [t for t in tasks if t.get("status") == "done"]
    critique = p.get("critique") or []
    critic_rejections = sum(1 for c in critique if any(v.get("verdict") != "accept" for v in c.get("verdicts", [])))
    replans = int(p.get("replans") or 0)
    blocked = sum(1 for t in tasks if t.get("status") == "blocked")
    retries = sum(max(0, int(t.get("attempts") or 0) - 1) for t in tasks)
    review = (p.get("review") or {}).get("verdict")
    first_pass = (p.get("stop_reason") == "completed" and critic_rejections == 0 and replans == 0 and retries == 0
                  and bool(tasks) and p.get("final_checks_passed") is not False and not p.get("final_repair") and review != "needs_changes")
    start = _time((p.get("plan_approval") or {}).get("at")) or _time(p.get("plan_accepted_at"))
    end = _time((p.get("mr") or {}).get("at"))
    hours = round((end - start).total_seconds() / 3600, 1) if start and end and end >= start else None
    budget = p.get("budget") or {}
    total = ((budget.get("usage") or {}).get("total")) or {}
    cost = budget.get("cost_usd") or total.get("cost_usd")
    when = _time((p.get("mr") or {}).get("at")) or _time(p.get("started_at"))
    return {"feature": p.get("feature"), "date": when.date().isoformat() if when else "",
            "risk": (p.get("risk") or {}).get("effective") or "", "status": p.get("stop_reason") or "running",
            "tasks": f"{len(done)}/{len(tasks)}", "first_pass": first_pass, "rework": retries + replans,
            "drift": p.get("drift") or drift(p.get("warnings")), "plan_to_mr_hours": hours,
            "rejections": {"critics": critic_rejections, "human": replans, "blocked": blocked},
            "review": review or "", "cost_usd": round(float(cost), 2) if cost else None,
            "premium_requests": total.get("premium_requests"), "mr": (p.get("mr") or {}).get("url")}


def collect(repo: Path) -> list[dict]:
    from . import openspec as osm, record
    lay = Layout(repo)
    rows, seen = [], set()
    paths = [(slug, lay.feature_dir(slug)) for slug in lay.list_features()]
    paths += [(cid, d / osm.SP_SUBDIR) for cid, d in osm.list_archived(repo)]
    for slug, path in paths:  # keyed by change id: active and archived changes
        p = record.read(path) if str(path) not in seen else None
        if not p:
            continue
        seen.add(str(path))
        row = feature_row(p)
        if row.get("status", "").startswith("preflight"):
            continue
        rows.append(row)
    vpaths = [(cid, d) for cid, d in osm.list_archived(repo)]
    vpaths += [(cid, Path(repo) / osm.CHANGES_DIR / cid) for cid in osm.list_active(repo)]
    have = {r["feature"] for r in rows}
    for cid, d in vpaths:
        vp = d / osm.SP_SUBDIR / osm.VERIFICATION_FILE
        if cid in have or not vp.exists():
            continue
        try:
            rows.append(interactive_row(json.loads(vp.read_text(encoding="utf-8"))))
            have.add(cid)
        except (OSError, ValueError):
            continue
    rows.sort(key=lambda r: r["date"], reverse=True)
    return rows


def interactive_row(v: dict) -> dict:
    """The row of a change built interactively, from its `semipilot verify` record."""
    when = _time(v.get("verified_at"))
    return {"feature": v.get("change"), "date": when.date().isoformat() if when else "",
            "risk": (v.get("risk") or {}).get("effective") or "",
            "status": "interactive (late)" if v.get("declared_after_build") else "interactive",
            "tasks": "—", "first_pass": None, "rework": "—", "drift": "—", "plan_to_mr_hours": None,
            "rejections": {"critics": "—", "human": "—", "blocked": "—"}, "review": "", "cost_usd": None,
            "premium_requests": None, "mr": None}


def _cost(r: dict) -> str:
    if r.get("cost_usd") is not None:
        return f"${r['cost_usd']:.2f}"
    if r.get("premium_requests"):
        return f"{r['premium_requests']:g} req"
    return "—"


def table(rows: list[dict]) -> str:
    L = ["| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    for r in rows:
        rej = r["rejections"]
        hours = "—" if r["plan_to_mr_hours"] is None else f"{r['plan_to_mr_hours']:g} h"
        L.append("| " + " | ".join([str(r["feature"]), r["date"], r["risk"] or "—", r["status"], r["tasks"],
                                    "—" if r["first_pass"] is None else ("yes" if r["first_pass"] else "no"),
                                    str(r["rework"]), r["drift"], hours,
                                    f"{rej['critics']} · {rej['human']} · {rej['blocked']}", r["review"] or "—",
                                    _cost(r)]) + " |")
    if not rows:
        L.append("| _no runs yet_ |" + " |" * (len(COLUMNS) - 1))
    return "\n".join(L)


def summary(rows: list[dict]) -> str:
    finished = [r for r in rows if r["status"] in ("completed", "completed_with_blocked")]
    inter = [r for r in rows if str(r["status"]).startswith("interactive")]
    tail = ""
    if inter:
        late = sum(1 for r in inter if r["status"].endswith("(late)"))
        share = round(100 * len(inter) / (len(inter) + len(finished)))
        tail = (f" {len(inter)} change(s) built interactively ({share}% of delivered"
                + (f"; {late} declared after the build" if late else "")
                + (f"; {sum(1 for r in inter if r['risk'] == 'medium')} medium risk" if any(r["risk"] == "medium" for r in inter) else "")
                + ").")
    if not finished:
        return ("No finished runs yet." + tail)
    fp = sum(1 for r in finished if r["first_pass"])
    hours = [r["plan_to_mr_hours"] for r in finished if r["plan_to_mr_hours"] is not None]
    out = f"{len(finished)} finished run(s): {fp} first pass ({round(100 * fp / len(finished))}%)"
    if hours:
        out += f", median plan → MR {sorted(hours)[len(hours) // 2]:g} h"
    drifted = sum(1 for r in finished if r["drift"] != "none")
    return out + f", {drifted} with drift from the plan." + tail


PARTS = (("specs and plans", ("scoper", "drafter", "planner", "plan-critic", "plan-fidelity-critic")), ("reviewing the specs", ("gate-critic",)),
         ("tests and code", ("test-writer", "test-fixer", "implementer", "builder")), ("reviewing the code", ("reviewer",)))


def everything(repo: Path) -> list[str]:
    """Every agent call made on this computer, also those no finished run counts: specs, their reviews, light builds, what was undone."""
    from . import forecast
    runs = Layout(repo).runs
    calls = [c for d in forecast._everywhere(runs) for f in d.glob("*/calls.jsonl") for c in forecast.read_calls(f)]
    if not calls:
        return []
    cost = sum(c.get("cost_usd") or 0 for c in calls)
    L = [f"Everything on this computer: {len(calls):,} agent calls, {sum(c['duration_s'] for c in calls) / 3600:.1f} hours"
         + (f", ${cost:,.2f} at list prices." if cost else ".")]
    known = {r for _, roles in PARTS for r in roles}
    for name, roles in PARTS + (("other", None),):
        mine = [c for c in calls if (c.get("role") in roles if roles else c.get("role") not in known)]
        part = sum(c.get("cost_usd") or 0 for c in mine) if cost else sum(c["duration_s"] for c in mine)
        if mine:
            L.append(f"  {name}: {len(mine):,} calls, " + (f"${part:,.2f} ({round(100 * part / cost)}%)" if cost else f"{part / 3600:.1f} hours"))
    t = forecast.backtest(forecast.history(runs)["builds"])
    if t:
        L.append(f"Time estimates: {round(100 * t['inside'])}% of {t['builds']} past builds ended inside the range they would have shown.")
    return L


def document(rows: list[dict], now: Optional[dt.datetime] = None) -> str:
    now = now or dt.datetime.now(dt.timezone.utc)
    return ("# Metrics\n\n"
            f"_Generated by `semipilot metrics --write` on {now.date().isoformat()} from the features' checkpoints; "
            "regenerate instead of editing. Columns: docs/metrics.md._\n\n"
            f"{summary(rows)}\n\n{table(rows)}\n")
