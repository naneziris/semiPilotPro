"""`semipilot chat`: the stage flow without a terminal. The worker is a real process of its own, the agents are fake."""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import step
from semipilot import chat, hooks, ready, stage as st
from semipilot.config import load_config
from test_hooks import run_hook
from test_stage import PLANNER, StageHarness, plan, a_test, change, code, draft, on, scope, T1

SRC = str(Path(__file__).resolve().parents[1] / "src")
CRITIC = step(stdout="### SPEC-CRITIC: APPROVED\nRisk tier: low — x\nNotes for the reviewer:\n- **A key:** the tests need\n  LOCAL_KEY.\n"
                     "- Second thing.\n\nScenarios (scenario → check):\n1. a › b\n")


@pytest.fixture
def sh(tmp_path, monkeypatch):
    h = StageHarness(tmp_path)
    monkeypatch.setenv("FAKE_FORGE_LOG", str(tmp_path / "forge.jsonl"))
    monkeypatch.setenv("PYTHONPATH", SRC)
    monkeypatch.delenv("CLAUDECODE", raising=False)
    yield h
    if chat.alive(h.repo):
        os.kill(chat.state(h.repo)["pid"], signal.SIGKILL)


def run(sh, *args, env=None, timeout=120):
    r = subprocess.run([sys.executable, "-m", "semipilot", "chat", *args], cwd=sh.repo, capture_output=True, text=True,
                       env={**os.environ, **(env or {})}, timeout=timeout)
    at = r.stdout.find("{")
    assert at >= 0, r.stdout + r.stderr
    return json.loads(r.stdout[at:])


def go(sh, *args, **kw):
    """A command, and then `wait`, like the skill does it."""
    out = run(sh, *args, **kw)
    return run(sh, "wait") if out["state"] == "working" else out


def config(sh, **kw):
    sh.cfg.update(kw)
    sh.save_cfg()
    sh.commit("config")


def test_the_whole_conversation(sh):
    a, b = change("add"), change("mul", build="light", needs=["add"])
    q = [{"question": "Whole numbers only?", "default": "yes", "split": False,
          "options": [{"label": "yes", "why": "simpler"}, {"label": "no", "why": "more work"}]}]
    sh.agents([scope(a, b, questions=q)], [draft(a, b)], ["add"], critic=[CRITIC],
              first={"SEMIPILOT LIGHT BUILD": [step(actions=[a_test("mul"), code("mul")])]})
    assert run(sh, "look")["state"] == "idle"
    asked = go(sh, "start", "a calculator")
    assert asked["state"] == "asking" and asked["kind"] == "question" and (asked["n"], asked["of"]) == (1, 1)
    assert asked["options"][1] == {"label": "no", "why": "more work"}

    p = go(sh, "answer", "no")
    assert p["kind"] == "approve" and p["title"] == "Calculator basics" and p["missing"] == []
    assert p["changes"][0]["true_when_done"] == ["add two numbers works"]
    assert p["changes"][0]["reviewer_notes"] == ["A key: the tests need LOCAL_KEY.", "Second thing."]
    assert sum("SEMIPILOT SCOPE" in c["prompt"] for c in sh.calls()) == 1                 # the answer only changes the specs
    assert "- Whole numbers only? -> no" in next(c["prompt"] for c in sh.calls() if "SEMIPILOT DRAFT" in c["prompt"])

    no = run(sh, "answer", "y")                                                           # a yes is not an answer here
    assert no["state"] == "refused" and 'chat approve "Calculator basics"' in no["why"]
    assert run(sh, "approve", "something else")["state"] == "refused"
    (chat.folder(sh.repo) / "answer.json").write_text(json.dumps({"id": chat.state(sh.repo)["asks"], "text": "y"}))
    time.sleep(1)                                                                         # nor is one written into the file
    assert run(sh, "look")["state"] == "asking"
    (chat.folder(sh.repo) / "answer.json").unlink()

    done = go(sh, "approve", "Calculator basics")
    assert done["state"] == "review" and done["request"].startswith("https://forge.example"), done
    assert [c["title"] for c in done["built"]] == ["add two numbers", "mul two numbers"] and done["not_built"] == []
    assert done["built"][0]["read_first"] and "cost_usd_list_price" in done
    assert (sh.repo / done["details"]).exists()
    assert not sh.git("status", "--porcelain").strip()
    assert "semiPilot is done" in sh.notes.read_text()

    sh.merge()
    assert go(sh, "go")["state"] == "idle"


def test_the_last_stage_left_something_it_asks_before_it_spends_anything(sh):
    a = change("add")
    sh.agents([scope(a, later=[{"title": "Multiply", "summary": "mul"}])], [draft(a)], ["add"])
    go(sh, "start", "a calculator")
    go(sh, "approve", "calculator basics")
    sh.merge()
    n = len(sh.calls())
    out = go(sh, "go")
    assert out["kind"] == "next" and out["later"] == [{"title": "Multiply", "summary": "mul"}]
    out = go(sh, "answer", "n")
    assert out["state"] == "idle" and out["next"] == ["Multiply"] and len(sh.calls()) == n


def test_changing_the_proposal_and_throwing_it_away(sh):
    a, b = change("add"), change("mul")
    sh.agents([scope(a, b), scope(a)], [draft(a, b), draft(a)], ["add"])
    assert len(go(sh, "start", "a calculator")["changes"]) == 2
    out = go(sh, "answer", "leave out mul")
    assert out["kind"] == "approve" and len(out["changes"]) == 1
    assert run(sh, "answer", "drop")["state"] == "refused"
    assert run(sh, "drop", "nope")["state"] == "refused"
    out = go(sh, "drop", "Calculator basics")
    assert out["state"] == "idle" and not sh.git("branch", "--list", "stage/*").strip()


def test_one_at_a_time_and_the_terminal_keeps_out(sh):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    go(sh, "start", "a calculator")
    assert run(sh, "start", "another thing")["state"] == "refused"
    assert run(sh, "go")["state"] == "refused"
    r = subprocess.run([sys.executable, "-m", "semipilot"], cwd=sh.repo, capture_output=True, text=True)
    assert r.returncode == 3 and "A chat is working on this" in r.stdout
    assert "waiting for you" in subprocess.run([sys.executable, "-m", "semipilot", "chat", "line"], cwd=sh.repo, capture_output=True, text=True).stdout


def test_a_killed_worker_loses_nothing_that_was_paid_for(sh):
    a = change("add")
    sh.agents([scope(a, questions=[{"question": "Sure?", "default": "yes"}])], [draft(a)], ["add"])
    go(sh, "start", "a calculator")
    os.kill(chat.state(sh.repo)["pid"], signal.SIGKILL)
    time.sleep(0.5)
    out = run(sh, "look")
    assert out["state"] == "stopped" and "interrupted" in out["why"] and out["request"] == "a calculator"
    assert go(sh, "start", out["request"])["kind"] == "question"
    assert go(sh, "answer", "yes")["kind"] == "approve"
    assert sum("SEMIPILOT SCOPE" in c["prompt"] for c in sh.calls()) == 1                 # the project was read once
    os.kill(chat.state(sh.repo)["pid"], signal.SIGKILL)
    time.sleep(0.5)
    n = len(sh.calls())
    assert run(sh, "look")["state"] == "proposed"
    assert go(sh, "go")["kind"] == "approve" and len(sh.calls()) == n                     # the proposal is still there


def test_stop_pauses_the_build_and_go_continues_it(sh):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    config(sh, checks=[{"name": "slow", "cmd": "test -e calc/add.py && sleep 3 || true"}, *sh.cfg["checks"]])
    go(sh, "start", "a calculator")
    assert run(sh, "approve", "Calculator basics")["state"] == "working"
    for _ in range(300):
        out = run(sh, "look")
        if "running your check: slow" in out.get("doing", "") and out["changes"][0].get("tasks"):
            break
        time.sleep(0.1)
    assert out["state"] == "working" and out["changes"][0]["status"] == "building", out
    assert "of 1 tasks" in subprocess.run([sys.executable, "-m", "semipilot", "chat", "line"], cwd=sh.repo, capture_output=True, text=True).stdout
    out = run(sh, "stop")
    assert out["state"] == "paused" and out["why"] == "stopped by you"
    assert go(sh, "go")["state"] == "review"


# ---------------------------------------------------------------- what has to be running
def test_what_is_missing_is_asked_for_before_the_build(sh, tmp_path):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    flag = tmp_path / "db-is-up"
    config(sh, ready=[{"name": "the database is running", "cmd": f"test -e {flag}", "fix": "Open Docker."}])
    out = go(sh, "start", "a calculator")
    assert out["missing"] == [{"name": "the database is running", "fix": "Open Docker."}]
    out = go(sh, "approve", "Calculator basics")
    assert out["kind"] == "ready" and out["fix"] == "Open Docker."
    flag.touch()
    assert go(sh, "answer", "y")["state"] == "review"


def test_a_database_that_stops_during_the_build_costs_no_attempt(sh, tmp_path):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    flag = tmp_path / "db-is-up"
    flag.touch()
    # the database goes away when the code appears, and the tests fail without it
    config(sh, ready=[{"name": "the database is running", "cmd": f"test -e {flag}", "fix": "Open Docker."}],
           checks=[{"name": "db", "cmd": f"if [ -e calc/add.py ] && [ ! -e {flag}.2 ]; then rm -f {flag}; touch {flag}.2; fi; test -e {flag}"},
                   *sh.cfg["checks"]])
    go(sh, "start", "a calculator")
    out = go(sh, "approve", "Calculator basics")
    assert out["kind"] == "ready", out
    flag.touch()
    assert go(sh, "answer", "y")["state"] == "review"
    assert sum("only task T1" in c["prompt"] for c in sh.calls()) == 1


def test_in_a_terminal_a_stopped_database_pauses_the_build(sh, tmp_path):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    flag = tmp_path / "db-is-up"
    flag.touch()
    config(sh, ready=[{"name": "the database is running", "cmd": f"test -e {flag}", "fix": "Open Docker."}],
           checks=[{"name": "db", "cmd": f"if [ -e calc/add.py ] && [ ! -e {flag}.2 ]; then rm -f {flag}; touch {flag}.2; fi; test -e {flag}"},
                   *sh.cfg["checks"]])
    code_, out = sh.say("a calculator", "y")
    assert code_ == 2 and "Paused: not yet: the database is running. Open Docker." in out
    flag.touch()
    assert sh.say(None)[0] == 0


def test_ready_starts_things_and_reads_only_the_named_values(tmp_path, monkeypatch):
    monkeypatch.delenv("LOCAL_KEY", raising=False)
    flag, said = tmp_path / "up", []
    cfg = {"ready": [{"name": "db", "cmd": f"test -e {flag}", "start": f"touch {flag}"}],
           "environment": {"from": "printf 'ANON=\"abc\"\\nSECRET=\"x\"\\n'", "names": {"LOCAL_KEY": "ANON"}}}
    assert ready.problems(cfg, tmp_path, said.append) == [] and "Starting" in said[0]
    assert os.environ["LOCAL_KEY"] == "abc" and "SECRET" not in os.environ
    monkeypatch.delenv("LOCAL_KEY")
    cfg["environment"]["names"] = {"LOCAL_KEY": "NOPE"}
    assert ready.problems(cfg, tmp_path)[0]["name"] == "LOCAL_KEY is set"


# ---------------------------------------------------------------- questions during the build
def test_an_agent_that_stops_with_a_question_gets_its_answer(sh):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"],
              first={on("add", T1): [step(stdout="BLOCKED: round up or down?"), step(actions=[code("add")])]})
    go(sh, "start", "a calculator")
    out = go(sh, "approve", "Calculator basics")
    assert out["kind"] == "blocked" and out["question"] == "round up or down?"
    assert go(sh, "answer", "down")["state"] == "review"
    assert any("settles it: down" in c["prompt"] for c in sh.calls())


def test_a_question_of_the_planner_that_comes_late_gets_its_answer(sh):
    a = change("add", risk="medium")
    sh.agents([scope(a, questions=[{"question": "One?", "default": "yes", "split": False}, {"question": "Two?", "default": "no", "split": False}])],
              [draft(a)], ["add"], first={on("add", PLANNER): [step(stdout="BLOCKED: which table?"), plan("add")]})
    assert go(sh, "start", "a calculator")["question"] == "One?"
    assert go(sh, "answer", "yes")["question"] == "Two?"
    assert go(sh, "answer", "maybe")["question"] == "which table?"
    out = go(sh, "answer", "the new one")
    assert out["kind"] == "approve" and out["changes"][0]["tasks"] == ["1.1 Add add; verify test_add passes"]


def test_skipping_that_question_leaves_the_change_out(sh):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"], first={on("add", T1): [step(stdout="BLOCKED: round up or down?")]})
    go(sh, "start", "a calculator")
    go(sh, "approve", "Calculator basics")
    out = go(sh, "answer", "skip")
    assert out["state"] == "proposed" and "round up or down" in out["stuck"][0]["why"]
    out = go(sh, "go")
    assert out["kind"] == "retry" and "round up or down" in out["why"]


# ---------------------------------------------------------------- only the person approves
def test_claude_code_has_to_ask_before_an_approval(sh):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    inside = {"CLAUDECODE": "1"}
    out = go(sh, "start", "a calculator", env=inside)
    assert out["kind"] == "approve"
    no = run(sh, "approve", "Calculator basics", env=inside)
    assert no["state"] == "refused" and "semipilot hooks" in no["why"]                    # the rule is not installed
    cfg = load_config(sh.repo)
    hooks.install(sh.repo, cfg)
    perms = json.loads((sh.repo / ".claude/settings.json").read_text())["permissions"]
    assert "Bash(semipilot chat approve *)" in perms["ask"] and "Bash(semipilot chat *)" in perms["allow"]
    assert hooks.asks_first(sh.repo)


@pytest.mark.parametrize("cmd,blocked", [
    ('semipilot chat approve "X"', False), ("semipilot chat look", False), ("cat .semipilot/runs/chat/state.json", False),
    ('~/.local/bin/semipilot chat approve "X"', True), ('python3 -m semipilot chat approve "X"', True),
    ('semipilot --repo . chat approve "X"', True), ("echo '{}' > .semipilot/runs/chat/answer.json", True), ("semipilot chat work go", True)])
def test_the_hook_blocks_detours_around_that_question(tmp_path, cmd, blocked):
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=tmp_path, check=True)
    hooks.install(tmp_path, load_config(tmp_path))
    code_, err = run_hook(tmp_path, "pre", {"tool_name": "Bash", "tool_input": {"command": cmd}})
    assert (code_ == 2) is blocked, err


def test_agents_of_a_build_cannot_use_semipilot(sh):
    cfg = load_config(sh.repo)
    assert "Bash(semipilot *)" in cfg["harnesses"]["claude"]["deny"] and "shell(semipilot)" in cfg["harnesses"]["copilot"]["deny"]


@pytest.mark.parametrize("text,want", [
    ("Notes for the reviewer: none\nScenarios (x):\n1. a", []), ("Notes for the reviewer: check the key\n\nScenarios", ["check the key"]),
    ("no notes at all", [])])
def test_the_critics_notes(text, want):
    assert st.Pilot.critic_notes(text) == want


# ---------------------------------------------------------------- what the chat shows
def test_what_to_show_is_written_by_semipilot(sh):
    a = change("add")
    q = [{"question": "Whole numbers only?", "default": "yes", "split": False,
          "options": [{"label": "yes", "why": "simpler"}, {"label": "no", "why": "more work"}]}]
    sh.agents([scope(a, questions=q)], [draft(a)], ["add"], critic=[CRITIC])
    out = go(sh, "start", "a calculator")
    assert "**Question:** Whole numbers only?" in out["show"] and "**yes** (suggested): simpler" in out["show"]
    assert out["choices"] == ["yes", "no"] and "do not shorten" in out["tell_the_person"]
    out = go(sh, "answer", "yes")
    assert "the tests need LOCAL_KEY" in out["show"] and "Second thing." in out["show"]                    # every note
    assert "**What you need to do now:** nothing" in out["show"] and out["choices"] == ["Build it", "Change something"]
    out = go(sh, "approve", "Calculator basics")
    first = out["show"].splitlines()[2]
    assert first.startswith("All checks pass. It took ") and out["request"] in out["show"]
    assert out["choices"][0] == "It's merged" and out["replies"]["It's merged"] == "go"


def test_after_the_merge_it_goes_back_to_main_not_to_a_side_branch(sh):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    sh.git("checkout", "-q", "-b", "side")
    out = go(sh, "start", "a calculator")
    assert out["kind"] == "confirm" and "not `main`" in out["show"]
    go(sh, "answer", "y")
    go(sh, "approve", "Calculator basics")
    # on the forge: the stage into `side`, then `side` into main. Here nothing is pulled yet.
    for into, what in (("side", "stage/calculator-basics"), ("main", "origin/side")):
        sh.git("checkout", "-q", into)
        sh.git("merge", "-q", "--no-ff", "-m", f"merge {what}", what)
        sh.git("push", "-q", "origin", into)
        sh.git("reset", "-q", "--hard", "HEAD^1")
    sh.git("checkout", "-q", "stage/calculator-basics")
    out = go(sh, "go")
    assert sh.git("branch", "--show-current").strip() == "main"


def test_a_finished_stage_names_its_archived_change_instead_of_copying_it(sh):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    go(sh, "start", "a calculator")
    go(sh, "approve", "Calculator basics")
    d, = (sh.repo / "harness-evals").iterdir()
    from semipilot import evals
    t = evals.load_yaml(d / "task.yaml")
    assert not (d / "change").exists() and t["change"].startswith("openspec/changes/archive/")
    assert (evals.change_dir(d, t) / "proposal.md").exists()


# ---------------------------------------------------------------- the spec critic, per risk
def test_low_risk_specs_are_read_by_the_cheaper_critic(sh):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    sh.cfg["harness"] = "claude"
    config(sh)
    go(sh, "start", "a calculator")
    critic = [c for c in sh.calls() if "Role: Gate 1 critic" in c["prompt"]]
    assert critic and critic[0]["argv"][critic[0]["argv"].index("--model") + 1] == "sonnet"


def test_a_critic_that_is_off_is_named_in_the_proposal(sh):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    config(sh, spec_critic={"low": "off"})
    out = go(sh, "start", "a calculator")
    assert not any("Role: Gate 1 critic" in c["prompt"] for c in sh.calls())
    assert out["kind"] == "approve" and "Not reviewed by a critic" in out["show"]


def test_a_rejected_spec_gets_two_rounds_and_the_second_only_checks_the_objection(sh):
    a = change("add")
    no = step(stdout="### SPEC-CRITIC: REJECTED\nThe rounding rule is missing.\n")
    sh.agents([scope(a)], [draft(a), draft(a), draft(a)], ["add"], critic=[no, no, no])
    out = go(sh, "start", "a calculator")
    crit = [c for c in sh.calls() if "Role: Gate 1 critic" in c["prompt"]]
    assert len(crit) == 2 and "rounding rule is missing" in crit[1]["prompt"] and "second look" in crit[1]["prompt"]
    assert out["kind"] == "objection" and "rounding rule" in out["show"]


def test_the_list_shows_everything_left_for_later_and_takes_things_off(sh):
    a = change("add")
    sh.agents([scope(a, later=[{"title": "Multiply", "summary": "mul"}, {"title": "Divide", "summary": "div"}])], [draft(a)], ["add"])
    go(sh, "start", "a calculator")
    out = go(sh, "approve", "Calculator basics")
    assert "After this, 2 more on the list" in out["show"]
    sh.merge()
    out = run(sh, "later")
    assert out["state"] == "later" and [i["title"] for i in out["items"]] == ["Multiply", "Divide"]
    assert "**On the list: 2**" in out["show"] and 'from "Calculator basics"' in out["show"]
    assert run(sh, "later", "drop nothing-like-it")["state"] == "refused"
    out = run(sh, "later", "drop Multiply")
    assert [i["title"] for i in out["items"]] == ["Divide"]
    out = go(sh, "go")
    assert out["kind"] == "next" and [x["title"] for x in out["later"]] == ["Divide"]


def test_the_proposal_shows_the_plan_from_tasks_md_and_the_exploration():
    from semipilot import chatshow
    lines, choices = chatshow.proposal({"title": "Own plans", "why": "One change.", "changes": [
        {"title": "Own plans", "what": "Build and save a plan", "risk": "low", "build": "full", "true_when_done": ["A saved plan is listed"],
         "tasks": ["1.1 Add the plans table", "1.2 Add the My plans page"], "folder": "openspec/changes/add-own-plans/"}],
        "explored": ".semipilot/stages/own-plans/explore.md"})
    text = "\n".join(lines)
    assert "**The plan (tasks.md):**" in text and "1.2 Add the My plans page" in text
    assert "**Built on what you explored:** `.semipilot/stages/own-plans/explore.md`" in text
    assert "(proposal.md, specs, design.md, tasks.md)" in text and choices[0] == "Build it"
