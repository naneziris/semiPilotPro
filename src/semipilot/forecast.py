"""What comes next, and when the person is needed: from how long the same steps took in this project before.

No model is asked and nothing is sent anywhere. The times come from the `calls.jsonl` every build leaves in `.semipilot/runs/`.
An estimate is a range of clock times, and there is none before MIN_BUILDS builds. It must never stop or slow a build: whoever
calls this gets None when anything is odd.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import statistics
import time
from pathlib import Path
from typing import Optional

MIN_BUILDS = 8       # below this a range would be a guess
NEWEST = 25          # what counts: a project, its checks and the models change
PAUSE = 15 * 60      # a longer gap between two calls is a pause (a usage limit, a night), not work
LOW, HIGH = 0.15, 0.85
CACHE, FRESH = "forecast.json", 3600
SPEC_ROLES = ("scoper", "drafter", "gate-critic")


# ------------------------------------------------------------------------------- what happened before
def read_calls(path: Path) -> list[dict]:
    out = []
    try:
        for l in Path(path).read_text(encoding="utf-8", errors="ignore").splitlines():
            try:
                d = json.loads(l)
            except ValueError:
                continue
            if isinstance(d, dict) and isinstance(d.get("at"), (int, float)) and isinstance(d.get("duration_s"), (int, float)):
                out.append(d)
    except OSError:
        pass
    return sorted(out, key=lambda d: d["at"])


def _span(calls: list[dict], until: Optional[float] = None) -> float:
    """Seconds of work from the first call to the end of the last, without pauses."""
    total, last = 0.0, None
    for c in calls:
        if last is not None and 0 < c["at"] - last <= PAUSE:
            total += c["at"] - last
        total += c["duration_s"]
        last = c["at"] + c["duration_s"]
    return total + (until - last if until and last and 0 < until - last <= PAUSE else 0)


def build_of(calls: list[dict]) -> Optional[dict]:
    """One finished full build in its parts, in minutes: the tests, the tasks, the end (full run and review)."""
    first = next((i for i, c in enumerate(calls) if c.get("role") == "implementer"), None)
    last = max((i for i, c in enumerate(calls) if c.get("role") == "implementer"), default=None)
    ends = [i for i, c in enumerate(calls) if c.get("role") == "reviewer"]
    if first is None or not ends or ends[-1] < last or not any(c.get("role") == "test-writer" for c in calls[:first]):
        return None
    tasks = {m.group(1) for c in calls if (m := re.match(r"(T\d+)-attempt", str(c.get("label"))))}
    if not tasks:
        return None
    start = next(i for i, c in enumerate(calls) if c.get("role") == "test-writer")  # a plan made before the approval is not the build
    tests, work = calls[start:first], calls[first:last + 1]
    end = calls[last + 1:ends[-1] + 1]
    return {"at": calls[start]["at"], "tasks": len(tasks), "tests": _span(tests, calls[first]["at"]) / 60,
            "work": _span(work, end[0]["at"]) / 60, "end": _span(end) / 60}


def _everywhere(runs: Path) -> list[Path]:
    """These runs, and those of the project's other copies."""
    from . import copies
    return list(dict.fromkeys([runs, *copies.runs(runs.parent.parent)])) if runs.name == "runs" else [runs]


def history(runs: Path) -> dict:
    """{"builds": [...], "light": [minutes], "roles": {role: [minutes]}}, oldest first."""
    builds, light, roles = [], {}, {}
    for f in (f for d in _everywhere(Path(runs)) for f in d.glob("*/calls.jsonl")):
        calls = read_calls(f)
        b = build_of(calls)
        if b:
            builds.append(b)
        for c in calls:
            if c.get("role") in SPEC_ROLES and c.get("kind") == "ok":
                roles.setdefault(c["role"], []).append((c["at"], c["duration_s"] / 60))
            elif c.get("role") == "builder" and c.get("label") not in ("edit", "look"):
                key = (f.parent.name, str(c.get("label")).rsplit("-", 1)[0])
                light.setdefault(key, []).append(c)
    return {"builds": sorted(builds, key=lambda b: b["at"]),
            "light": [m for _, m in sorted((cs[0]["at"], _span(cs) / 60) for cs in light.values())],
            "roles": {r: [m for _, m in sorted(v)] for r, v in roles.items()}}


def quantile(values: list[float], q: float) -> float:
    v = sorted(values)
    at = q * (len(v) - 1)
    lo = int(at)
    return v[lo] + (v[min(lo + 1, len(v) - 1)] - v[lo]) * (at - lo)


def model(past: dict) -> Optional[dict]:
    """Minutes per part, and how far off a whole build is from it. None when there is too little to go by."""
    b = past["builds"][-NEWEST:]
    if len(b) < MIN_BUILDS:
        return None
    med = statistics.median
    m = {"tests": med([x["tests"] for x in b]), "task": med([x["work"] / x["tasks"] for x in b]), "end": med([x["end"] for x in b]),
         "tests_long": quantile([x["tests"] for x in b], HIGH), "task_long": quantile([x["work"] / x["tasks"] for x in b], HIGH),
         "end_long": quantile([x["end"] for x in b], HIGH), "builds": len(b)}
    off = [(x["tests"] + x["work"] + x["end"]) / max(0.1, whole(m, x["tasks"])) for x in b]
    m["low"], m["high"] = quantile(off, LOW), quantile(off, HIGH)
    light = past["light"][-NEWEST:]
    m["light"] = [med(light), quantile(light, LOW), quantile(light, HIGH)] if len(light) >= MIN_BUILDS else None
    m["roles"] = {r: [med(v[-NEWEST:]), quantile(v[-NEWEST:], LOW), quantile(v[-NEWEST:], HIGH)] for r, v in past["roles"].items() if len(v) >= MIN_BUILDS}
    return m


def whole(m: dict, tasks: int) -> float:
    return m["tests"] + m["task"] * tasks + m["end"]


def backtest(builds: list[dict]) -> Optional[dict]:
    """Every past build estimated from the ones before it only: how often it ended inside the range it would have shown."""
    hit, off = 0, []
    for i in range(MIN_BUILDS, len(builds)):
        m, x = model({"builds": builds[:i], "light": [], "roles": {}}), builds[i]
        real, say = x["tests"] + x["work"] + x["end"], whole(m, x["tasks"])
        off.append(abs(real - say) / real if real else 0)
        hit += say * m["low"] - 2.5 <= real <= say * m["high"] + 2.5  # shown in steps of five minutes
    return {"builds": len(off), "inside": hit / len(off), "median_error": statistics.median(off)} if off else None


# ------------------------------------------------------------------------------- now
def _json(path: Path) -> dict:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def learn(repo: Path, fresh: bool = False) -> Optional[dict]:
    """The model of this project, kept in a file: a status line asks every few seconds."""
    from .config import Layout
    runs = Layout(Path(repo)).runs
    f, now = runs / CACHE, time.time()
    old = _json(f)
    if old and not fresh and 0 <= now - float(old.get("at") or 0) < FRESH:
        return old.get("model")
    past = history(runs)
    out = {"at": now, "model": model(past), "builds": len(past["builds"])}
    if runs.is_dir():
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(out), encoding="utf-8")
        tmp.replace(f)
    return out["model"]


def seen(repo: Path) -> int:
    from .config import Layout
    return int(_json(Layout(Path(repo)).runs / CACHE).get("builds") or 0)


def _stage(runs: Path) -> dict:
    files = sorted(Path(runs).glob("stage-*.json"), key=lambda f: f.stat().st_mtime)
    return _json(files[-1]) if files else {}


def _left(usual: float, spent: float) -> float:
    return max(usual - spent, usual * 0.15)


def _position(repo: Path, c: dict, m: dict, now: float) -> tuple[float, str, bool, float]:
    """(minutes left, where it is in words, is this step taking longer than usual, how much longer it often takes) for the change being built."""
    from .config import Layout
    lay = Layout(Path(repo))
    p = _json(lay.progress(c["id"]))
    tasks = p.get("tasks") or []
    total = len(tasks) or int(c.get("n") or 1)
    calls = read_calls(lay.runs / str(p.get("run_id") or "none") / "calls.jsonl")
    done = sum(t.get("status") in ("done", "blocked") for t in tasks)
    if not p.get("tests_commit"):
        since = calls[0]["at"] if calls else now
        try:
            since = calls[0]["at"] if calls else dt.datetime.fromisoformat(str(p.get("started_at"))).timestamp()
        except ValueError:
            pass
        spent = (now - since) / 60 if 0 <= now - since < 7200 else 0
        return _left(m["tests"], spent) + m["task"] * total + m["end"], "tests", spent > m["tests_long"], m["tests_long"] - m["tests"]
    if tasks and done < total:
        at = next((t for t in tasks if t.get("status") not in ("done", "blocked")), {})
        mine = [x for x in calls if str(x.get("label")).startswith(f"{at.get('id')}-")]
        before = [x["at"] + x["duration_s"] for x in calls if x not in mine]
        since = mine[0]["at"] if mine else max(before, default=now)
        spent = (now - since) / 60 if 0 <= now - since < 7200 else 0
        work = [x for x in calls if x not in mine and re.match(r"T\d+-", str(x.get("label")))]
        pace = _span(work, since) / 60 / done / m["task"] if done and work and m["task"] else 1.0  # this change against the usual one
        task = m["task"] * min(2.0, max(0.6, (1 + pace) / 2))
        return (_left(task, spent) + task * (total - done - 1) + m["end"], f"task {done + 1} of {total}", spent > m["task_long"],
                max(task, m["task_long"]) - task + task * 0.25 * (total - done))
    since = max((x["at"] + x["duration_s"] for x in calls if x.get("role") == "implementer"), default=now)
    spent = (now - since) / 60 if 0 <= now - since < 7200 else 0
    return _left(m["end"], spent), "last checks and review", spent > m["end_long"] + 5, m["end_long"]


def _clock(t: float) -> str:
    return dt.datetime.fromtimestamp(t).strftime("%H:%M")


def when(low: float, high: float, now: float) -> str:
    """Minutes from now as clock times in steps of five minutes."""
    if high < 5:
        return "in a few minutes"
    step = 300
    a, b = (now + low * 60) // step * step, -(-(now + high * 60) // step) * step
    a = max(a, now // step * step + (step if low >= 1 else 0))
    return f"about {_clock(b)}" if b - a <= step else f"{_clock(a)}–{_clock(b)}"


def look(repo: Path, doing: str = "", since: Optional[float] = None, now: Optional[float] = None) -> Optional[dict]:
    """{"phases": [{"name", "state", "at"}], "when", "low", "high", "for", "long"}: None when nothing is being worked on, `when` is '' without
    enough builds to go by. `doing`: the live line's words, `since`: when that call began."""
    from .config import Layout
    now = time.time() if now is None else now
    runs = Layout(Path(repo)).runs
    m, s = learn(repo), _stage(runs)
    changes = [c for c in s.get("changes") or [] if c.get("round", 1) == int(s.get("round") or 1)]
    if s.get("status") == "building" and changes:
        mids, lows, highs, phases, long = [], [], [], [{"name": "specs and your approval", "state": "done", "at": ""}], False
        for c in changes:
            st = c.get("status")
            if st in ("done", "stuck", "skipped"):
                phases.append({"name": c["title"], "state": "done" if st == "done" else "left out", "at": ""})
                continue
            n, at, more = int(c.get("n") or 1), "", 0.0
            if m:
                lo, hi = m["low"], m["high"]
                if c.get("build") == "light":
                    mid, lo, hi = (m["light"][0], m["light"][1] / m["light"][0], m["light"][2] / m["light"][0]) if m["light"] else (m["task"] * n, lo, hi)
                    if st == "building" and since:
                        long = now - since > mid * hi * 60
                        mid = _left(mid, (now - since) / 60)
                elif st == "building":
                    mid, at, long, more = _position(repo, c, m, now)
                else:
                    mid = whole(m, n)
                hi += 0.5 if long else 0
                mids.append(mid)
                lows.append(mid * max(0.0, 1 - lo))
                highs.append(mid * max(0.0, hi - 1) + more)
            elif st == "building" and c.get("build") != "light":
                at = _position(repo, c, {k: 0.0 for k in ("tests", "task", "end", "tests_long", "task_long", "end_long")}, now)[1]
            phases.append({"name": c["title"], "state": "now" if st == "building" else "next", "at": at})
        phases.append({"name": "your review", "state": "next", "at": ""})
        mid = sum(mids)
        low, high = mid - sum(x * x for x in lows) ** 0.5, mid + sum(x * x for x in highs) ** 0.5
        return {"phases": phases, "for": "your review", "long": bool(m) and long, "low": low if m else None, "high": high if m else None,
                "when": when(low, high, now) if m else ""}
    role = next((r for r, w in (("scoper", "reading the project"), ("drafter", "writing the specs"), ("gate-critic", "reviewing the specs"))
                 if doing.startswith(w)), "")
    if not role:
        return None
    at = SPEC_ROLES.index(role)
    phases = [{"name": n, "state": "done" if i < at else "now" if i == at else "next", "at": ""}
              for i, n in enumerate(("reading the project", "writing the specs", "reviewing the specs"))]
    phases += [{"name": "your approval", "state": "next", "at": ""}, {"name": "the build", "state": "next", "at": ""},
               {"name": "your review", "state": "next", "at": ""}]
    have, todo = (m or {}).get("roles") or {}, SPEC_ROLES[at:]
    if not all(r in have for r in todo):
        return {"phases": phases, "for": "your approval", "long": False, "low": None, "high": None, "when": ""}
    spent = max(0.0, (now - since) / 60) if since else 0.0
    ends = [have[r][1] for r in todo], [have[r][2] for r in todo]
    low = max(0.0, (ends[0][0] if role == "scoper" else sum(ends[0])) - spent)  # the first one may end with a question
    return {"phases": phases, "for": "your answer" if role == "scoper" else "your approval", "long": spent > have[role][2], "low": low,
            "high": max(sum(ends[1]) - spent, have[role][0] * 0.5), "when": when(low, max(sum(ends[1]) - spent, have[role][0] * 0.5), now)}


def short(repo: Path, doing: str = "", since: Optional[float] = None) -> str:
    """`you 14:05–14:20`, for a line that has little room. '' when there is nothing to go by."""
    try:
        x = look(repo, doing, since)
        return f"you {x['when']}" + (" (longer than usual)" if x["long"] else "") if x and x["when"] else ""
    except Exception:  # noqa: BLE001 — an estimate must never stop a build
        return ""


def lines(repo: Path, doing: str = "", since: Optional[float] = None, fresh: bool = False) -> list[str]:
    """The whole way, one step per line, and when the person is needed."""
    try:
        if fresh:
            learn(repo, fresh=True)
        x = look(repo, doing, since)
        if not x:
            return []
        marks = {"done": "✓", "now": "▸", "next": "·", "left out": "–"}
        L = [f"{marks[p['state']]} {p['name']}" + (f": {p['at']}" if p["at"] else "") for p in x["phases"]]
        if x["when"]:
            L.append(f"You are needed {x['when']} for {x['for']}, unless it has a question." + (" This step takes longer than usual." if x["long"] else ""))
        else:
            n = seen(repo)
            L.append(f"No time estimate yet: it needs {MIN_BUILDS} finished builds to go by" + (f", this project has {n}." if n < MIN_BUILDS else "."))
        return L
    except Exception:  # noqa: BLE001
        return []
