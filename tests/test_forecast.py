"""When the person is needed: from the times of past builds, never from a model, and never in the way of a build."""
import json
import time
from pathlib import Path

import pytest

from semipilot import activity, chat, chatshow, forecast, metrics
from semipilot.config import Layout


def call(role, label, at, minutes, cost=1.0):
    return {"at": at, "role": role, "label": label, "kind": "ok", "duration_s": minutes * 60, "cost_usd": cost}


def put(runs, name, calls):
    (runs / name).mkdir(parents=True, exist_ok=True)
    (runs / name / "calls.jsonl").write_text("".join(json.dumps(c) + "\n" for c in calls) + "not json\n")


def a_build(at, tasks, pace=1.0):
    out, t = [call("test-writer", "test-writer", at, 4 * pace)], at + 240 * pace
    for n in range(1, tasks + 1):
        out.append(call("implementer", f"T{n}-attempt1", t, 5 * pace))
        t += 300 * pace
    return out + [call("reviewer", "reviewer", t, 2 * pace)]


@pytest.fixture
def repo(tmp_path):
    return tmp_path


def past(repo, n=12, now=None):
    now = now or time.time()
    for i in range(n):
        t = now - (n - i + 1) * 86400
        put(Layout(repo).runs, f"b{i}-1", a_build(t, 2 + i % 3, 0.9 + 0.02 * (i % 11)))
        put(Layout(repo).runs, f"stage-{i}", [call("scoper", "scope", t - 900, 1), call("drafter", "draft", t - 800, 3), call("gate-critic", "critic", t - 500, 1)])


def building(repo, now, done=1, total=4, tests=True, since=300, changes=1):
    runs, cid = Layout(repo).runs, "add-x"
    start = now - since - 240 - 300 * done
    put(runs, "add-x-1", (a_build(start, done)[:-1] if tests else []) + ([call("implementer", f"T{done + 1}-attempt1", now - since, 0.1)] if tests else []))
    f = Layout(repo).progress(cid)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"run_id": "add-x-1", "tests_commit": "abc" if tests else None, "started_at": "",
                             "tasks": [{"id": f"T{i}", "title": f"t{i}", "status": "done" if i <= done else "in_progress" if i == done + 1 else "pending"}
                                       for i in range(1, total + 1)]}))
    (runs / "stage-s.json").write_text(json.dumps({"status": "building", "round": 1, "changes": [
        {"id": cid if not i else f"c{i}", "title": f"Change {i + 1}", "status": "building" if not i else "approved", "build": "full", "n": total}
        for i in range(changes)]}))


def test_parts_of_a_build_without_the_pauses():
    calls = a_build(1000, 2)
    b = forecast.build_of(calls)
    assert (b["tasks"], round(b["tests"]), round(b["work"]), round(b["end"])) == (2, 4, 10, 2)
    late = [{**c, "at": c["at"] + (36000 if c["label"] != "test-writer" else 0)} for c in calls]     # a night in between
    assert round(forecast.build_of(late)["tests"]) == 4
    assert forecast.build_of(calls[:-1]) is None and forecast.build_of([]) is None                     # not finished


def test_no_estimate_before_enough_builds(repo):
    past(repo, 7)
    building(repo, time.time())
    L = forecast.lines(repo)
    assert "No time estimate yet: it needs 8 finished builds to go by, this project has 7." in L[-1]
    assert "▸ Change 1: task 2 of 4" in L and forecast.short(repo) == ""


def test_the_way_ahead_and_a_range_that_narrows(repo):
    now = time.time()
    past(repo)
    building(repo, now, done=0, tests=False)
    early = forecast.look(repo, now=now)
    building(repo, now, done=3, since=60)
    late = forecast.look(repo, now=now)
    assert 18 < early["low"] < 26 < early["high"] < 32 and 4 < late["low"] < 6.1 < late["high"] < 9
    L = forecast.lines(repo)
    assert L[0] == "✓ specs and your approval" and L[1] == "▸ Change 1: task 4 of 4" and L[2] == "· your review"
    assert L[-1].startswith("You are needed ") and L[-1].endswith("for your review, unless it has a question.")
    building(repo, now, done=3, since=60, changes=2)
    assert forecast.look(repo, now=now)["low"] > late["high"] + 10


def test_a_step_that_takes_long_says_so_and_never_runs_out(repo):
    now = time.time()
    past(repo)
    building(repo, now, done=1, since=3000)
    x = forecast.look(repo, now=now)
    assert x["long"] and x["low"] > 5 and "longer than usual" in forecast.short(repo)


def test_before_the_approval(repo):
    past(repo)
    x = forecast.look(repo, "writing the specs · drafter · opus", time.time() - 60)
    assert x["for"] == "your approval" and [p["state"] for p in x["phases"]][:3] == ["done", "now", "next"] and 1 < x["low"] <= x["high"] < 6
    assert forecast.look(repo, "reading the project · scoper")["for"] == "your answer"
    assert forecast.look(repo, "something else") is None


def test_clock_times_in_steps_of_five():
    noon = time.mktime((2027, 1, 4, 12, 2, 0, 0, 0, -1))
    assert forecast.when(20, 44, noon) == "12:20–12:50" and forecast.when(11, 12, noon) == "about 12:15" and forecast.when(1, 3, noon) == "in a few minutes"


def test_it_is_never_in_the_way(repo, monkeypatch):
    assert forecast.short(repo / "nowhere") == "" and forecast.lines(repo) == []
    past(repo)
    (Layout(repo).runs / "stage-s.json").write_text('{"status": "building", "changes": [3]}')
    assert forecast.short(repo) == "" and forecast.lines(repo) == []
    monkeypatch.setattr(activity, "outlook", lambda text: 1 / 0)
    with activity.Activity("x") as a:
        assert a.ahead == ""


def test_the_status_line_keeps_the_time(repo, monkeypatch):
    now = time.time()
    past(repo)
    building(repo, now)
    monkeypatch.setattr(chat, "alive", lambda r: True)
    for doing in ("writing the code · implementer · sonnet", "writing a very long thing " * 6):
        chat._write(chat.folder(repo) / "state.json", {"doing": doing, "since": now - 30, "pid": 1})
        out = chat.line(repo)
        assert out.startswith("semiPilot: 1 of 4 tasks") and len(out) <= 100 and " · you " in out and ":" in out.split(" · you ")[1], out
    chat._write(chat.folder(repo) / "state.json", {"asked": {"id": 1}, "pid": 1})
    assert chat.line(repo) == "semiPilot is waiting for you"


def test_the_chat_shows_the_way_ahead():
    out = chatshow.add({"state": "working", "doing": "writing the code", "ahead": ["✓ a", "▸ b"]})["show"]
    assert "✓ a" in out and "▸ b" in out


def test_backtest_and_what_everything_cost(repo):
    past(repo, 20)
    t = forecast.backtest(forecast.history(Layout(repo).runs)["builds"])
    assert t["builds"] == 12 and t["inside"] > 0.7
    text = "\n".join(metrics.everything(repo))
    assert "agent calls" in text and "reviewing the specs: 20 calls, $20.00" in text and "% of 12 past builds" in text
    assert metrics.everything(repo / "none") == []
