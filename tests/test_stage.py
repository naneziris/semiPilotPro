"""Stages: `semipilot "what I want"` and `semipilot` — one conversation, one approval, changes one after another on one
branch, one draft request."""
import datetime as dt
import json
import subprocess
import sys
import time

import pytest
import yaml

from conftest import ACCEPT, OpenSpecHarness, REVIEW_OK, step, write
from semipilot import cli, stage as st
from semipilot.config import load_config
from semipilot.runner import quota_reset
from test_forge import FAKE_FORGE, forge_calls

PROPOSAL = """# Proposal: {title}

## Why

People asked for it.

## What Changes

- {title}

## Capabilities

### New Capabilities
- `{area}`: {title}

## Impact

- calc

## Risk

{risk} — the tests would not catch overflow.
{extra}"""
SPEC = """# Spec Delta

## Purpose

What {area} does for the people who use this project every day.

## ADDED Requirements

### Requirement: {title}
The system SHALL do it.

#### Scenario: {title} works [check: test_{fn}]
- **WHEN** {fn} is called with 2 and 3
- **THEN** the result is right
"""
OPS = {"add": ("+", 5), "mul": ("*", 6), "sub": ("-", -1)}


def change(fn, risk="low", build="full", needs=(), **kw):
    return {"id": f"add-{fn}", "title": f"{fn} two numbers", "kind": "feat", "summary": fn, "risk": risk, "build": build,
            "needs": [f"add-{n}" for n in needs], **kw}


def scope(*changes, **kw):
    return step(stdout=json.dumps({"kind": "stage", "title": "Calculator basics", "why": "Small and useful on its own.",
                                   "questions": [], "changes": list(changes), "packages": [], "later": [], **kw}))


def draft(*changes, area=None):
    acts = []
    for c in changes:
        fn, d = c["id"][4:], f"openspec/changes/{c['id']}"
        kw = {"title": c["title"], "area": area or fn, "fn": fn, "risk": c["risk"],
              "extra": "\nDelivery: interactive — one function\n" if c["build"] == "light" else ""}
        acts += [write(f"{d}/proposal.md", PROPOSAL.format(**kw)), write(f"{d}/specs/{kw['area']}/spec.md", SPEC.format(**kw)),
                 write(f"{d}/tasks.md", f"# Tasks\n\n- [ ] 1.1 Add {fn}; verify test_{fn} passes\n")]
    return step(stdout="DRAFTED", actions=acts)


def plan(fn, files=None):
    return step(stdout=json.dumps({"feature": f"add-{fn}", "tasks": [
        {"id": "T1", "title": f"{fn} function", "description": f"Add {fn}(a, b) to the calculator package.", "depends_on": [], "expected_files": files or [f"calc/{fn}.py"],
         "acceptance_checks": [f"test_{fn}"], "size": "S", "interfaces": [f"calc.{fn}:{fn}(a, b)"], "covers": ["1.1"]}]}))


def a_test(fn):
    return write(f"tests/test_{fn}.py", f"from calc.{fn} import {fn}\n\ndef test_{fn}():\n    assert {fn}(2, 3) == {OPS[fn][1]}\n")


def code(fn, ok=True):
    return write(f"calc/{fn}.py", f"def {fn}(a, b):\n    return a {OPS[fn][0] if ok else '//'} b\n")


def on(fn, phrase):
    """A fake-agent pattern: this phrase, in a prompt about the change that adds `fn`."""
    return f"(?=.*{phrase})(?=.*openspec/changes/add-{fn}/)"


PLANNER, WRITER, T1 = "Output \\*\\*only\\*\\* a JSON object matching", "You are the test-writer", "Implement \\*\\*only task T1\\*\\*"


class StageHarness(OpenSpecHarness):
    def __init__(self, tmp_path, **kw):
        import shutil
        super().__init__(tmp_path, **kw)
        shutil.rmtree(self.change_dir)
        (self.repo / "AGENTS.md").write_text("# calc\nTests: pytest\n")
        (self.repo / "calc").mkdir()
        (self.repo / "calc" / "__init__.py").write_text("")
        (self.repo / "tests").mkdir()
        (self.repo / "tests" / "test_smoke.py").write_text("def test_smoke():\n    import calc\n")
        self.cfg["notify"] = {"desktop": False, "command": f"echo \"$SEMIPILOT_TITLE|$SEMIPILOT_MESSAGE\" >> {tmp_path}/notes"}
        self.cfg["forge"]["provider"] = "gitlab"
        self.cfg["forge"]["commands"] = {
            "issue_view": [sys.executable, FAKE_FORGE, "issue", "view", "{ref}"],
            "mr_create": [sys.executable, FAKE_FORGE, "mr", "create", "--title", "{title}", "--body-file", "{body_file}",
                          "--base", "{base}", "--head", "{branch}"],
            "mr_update": [sys.executable, FAKE_FORGE, "mr", "create", "--update", "{url}"]}
        self.save_cfg()
        self.bare = tmp_path / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.bare)], check=True)
        self.git("remote", "add", "origin", str(self.bare))
        self.commit("setup")
        self.git("push", "-q", "-u", "origin", "main")
        self.notes, self.slept, self.asked = tmp_path / "notes", [], []

    def save_cfg(self):
        (self.repo / ".semipilot" / "config.yaml").write_text(
            yaml.safe_dump({k: v for k, v in self.cfg.items() if not k.startswith("_")}))

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-qm", msg)

    def agents(self, scopes, drafts, fns=(), **over):
        """The fake agents' answers. `fns`: functions built by the loop; over: pattern → steps, tried first."""
        first = over.pop("first", {})
        r = dict(first)
        r.update({"SEMIPILOT SCOPE": scopes, "SEMIPILOT DRAFT": drafts,
                  "Review the OpenSpec change": over.pop("critic", [step(stdout="### SPEC-CRITIC: APPROVED\n")])})
        for fn in fns:
            r[on(fn, PLANNER)] = [plan(fn)]
            r[on(fn, WRITER)] = [step(actions=[a_test(fn)])]
            r[on(fn, T1)] = [step(actions=[code(fn)])]
        r.update({"You are the plan-fidelity critic": [ACCEPT], "You are the plan-critic": [ACCEPT],
                  "You are the reviewer": [step(stdout=json.dumps(REVIEW_OK))]})
        r.update(first)
        self.scenario_path.write_text(json.dumps({"responses": r}))
        from pathlib import Path
        Path(str(self.scenario_path) + ".counters").unlink(missing_ok=True)

    def pilot(self, answers=()):
        said, left = [], list(answers)

        def ask(prompt):
            self.asked.append(prompt)
            if not left:
                raise st.NeedsPerson(prompt)
            said.append(prompt + left[0])
            return left.pop(0)

        p = st.Pilot(self.repo, load_config(self.repo), say=said.append, ask=ask, sleep_fn=self.slept.append)
        p.said = said
        return p

    def say(self, text, *answers):
        """`semipilot "text"` (or `semipilot` for None) in a terminal; returns (exit code, everything on the screen)."""
        p = self.pilot(answers)
        code = self.do(lambda: p.request(text) if text else p.go_on())
        return code, "\n".join(p.said)

    def merge(self, how="squash"):
        """What a person does on the forge: merge the stage's branch into main there, not here."""
        branch = self.git("rev-parse", "--abbrev-ref", "HEAD").strip()
        self.git("checkout", "-q", "main")
        if how == "squash":
            self.git("merge", "-q", "--squash", branch)
            self.git("commit", "-qm", "squashed")
        else:
            self.git("merge", "-q", "--no-ff", "-m", "merge", branch)
        self.git("push", "-q", "origin", "main")
        self.git("reset", "-q", "--hard", "HEAD~1" if how == "squash" else "HEAD^1")
        self.git("checkout", "-q", branch)

    def files(self, ref="HEAD"):
        return self.git("ls-tree", "-r", "--name-only", ref).split()

    def current(self):
        return next(s for s in [st.load(self.repo, p.stem[6:]) for p in (self.repo / ".semipilot/runs").glob("stage-*.json")]
                    if s.status != "dropped")


@pytest.fixture
def sh(tmp_path, monkeypatch):
    h = StageHarness(tmp_path)
    monkeypatch.setenv("FAKE_FORGE_LOG", str(tmp_path / "forge.jsonl"))
    h.forge_log = tmp_path / "forge.jsonl"
    return h


# ---------------------------------------------------------------- the whole way
def test_two_changes_one_approval_one_request_then_merged(sh):
    a, b = change("add"), change("mul", build="light", needs=["add"])
    sh.agents([scope(a, b)], [draft(a, b)], ["add"], first={"SEMIPILOT LIGHT BUILD": [step(actions=[a_test("mul"), code("mul")])]})
    code_, out = sh.say("a calculator", "y")
    assert code_ == 0, out
    assert "add two numbers works" in out and "full build" in out and "light build" in out      # what will be true, in plain words
    assert len(sh.asked) == 1                                                                    # one stop: the approval
    assert "2 of 2 changes built" in out and "https://forge.example" in out
    files = sh.files()
    assert "calc/add.py" in files and "calc/mul.py" in files
    assert "openspec/specs/add/spec.md" in files and "openspec/specs/mul/spec.md" in files       # archived on the branch
    assert not any(f.startswith("openspec/changes/add-") for f in files)
    assert sh.git("rev-parse", "--abbrev-ref", "HEAD").strip() == "stage/calculator-basics"
    assert sh.git("log", "--oneline", "main") .count("\n") == 2                                  # main is untouched
    create = forge_calls(sh.forge_log)
    assert len(create) == 1 and create[0][:2] == ["mr", "create"]
    body = (sh.repo / ".semipilot/runs/stage-calculator-basics-sections/mr-description.md").read_text()
    assert "| add two numbers | low | 2 lines | full | ship |" in body and "test_mul" in body
    assert "semiPilot is done" in sh.notes.read_text()
    assert not sh.git("status", "--porcelain").strip()

    code_, out = sh.say(None)                                                                    # not merged yet
    assert code_ == 0 and "waits for your review" in out
    sh.merge("squash")
    code_, out = sh.say(None)                                                                    # pulls main by itself
    assert "merged." in out and "Nothing to continue" in out
    assert sh.git("rev-parse", "--abbrev-ref", "HEAD").strip() == "main" and "calc/mul.py" in sh.files()


@pytest.mark.parametrize("how", ["squash", "merge"])
def test_the_next_stage_comes_after_the_merge(sh, how):
    a, b = change("add"), change("mul")
    sh.agents([scope(a, later=[{"title": "Multiply", "summary": "mul"}]), scope(b, title="Multiplying")], [draft(a), draft(b)], ["add", "mul"])
    code_, out = sh.say("a calculator", "y")
    assert code_ == 0 and "Stage 1 of 2" in out and "Later: Multiply" in out
    sh.merge(how)
    code_, out = sh.say(None, "y", "y")
    assert code_ == 0 and "• Multiply" in out and "Stage 2: " not in out.split("merged.")[0]
    prompt = [c for c in sh.calls() if "SEMIPILOT SCOPE" in c["prompt"]][-1]["prompt"]
    assert "a calculator" in prompt and "add two numbers (add-add)" in prompt                    # it knows the goal and what exists
    sh.merge(how)
    assert "Nothing to continue" in sh.say(None)[1]


# ---------------------------------------------------------------- the conversation
def test_questions_come_first_and_only_a_different_answer_costs_a_second_look(sh):
    a = change("add")
    q = {"questions": [{"question": "Integers only?", "default": "yes"}, {"question": "Round?", "default": "no"}]}
    sh.agents([scope(a, **q), scope(a)], [draft(a)], ["add"])
    sh.say("add numbers", "", "", "n")
    assert sum("SEMIPILOT SCOPE" in c["prompt"] for c in sh.calls()) == 1                        # both suggestions accepted
    assert "- Integers only? -> yes" in [c for c in sh.calls() if "SEMIPILOT DRAFT" in c["prompt"]][0]["prompt"]

    sh.do(lambda: sh.pilot(["y"]).drop())
    sh.calls_path.unlink()
    sh.agents([scope(a, **q), scope(a, **q)], [draft(a)], ["add"])
    sh.say("add numbers", "no", "", "n")
    scopes = [c["prompt"] for c in sh.calls() if "SEMIPILOT SCOPE" in c["prompt"]]
    assert len(scopes) == 2 and "- Integers only? -> no" in scopes[1]


def test_an_answer_other_than_yes_changes_the_proposal(sh):
    a, b = change("add"), change("mul")
    sh.agents([scope(a, b), scope(a)], [draft(a, b), draft(a)], ["add"])
    code_, out = sh.say("a calculator", "leave out mul", "n")
    assert code_ == 3 and not (sh.repo / "openspec/changes/add-mul").exists()
    last = [c["prompt"] for c in sh.calls() if "SEMIPILOT DRAFT" in c["prompt"]][-1]
    assert "leave out mul" in last
    assert sum("Review the OpenSpec change `add-add`" in c["prompt"] for c in sh.calls()) == 1   # unchanged text: not reviewed again
    code_, out = sh.say(None, "y")                                                               # comes back where it was
    assert code_ == 0 and "1 of 1 change built" in out


def test_a_rejected_draft_is_fixed_and_a_stubborn_one_cannot_be_approved(sh):
    a = change("add")
    no = step(stdout="### SPEC-CRITIC: REJECTED\nRequired fix: say what happens with text")
    sh.agents([scope(a)], [draft(a)], ["add"], critic=[no, step(stdout="### SPEC-CRITIC: APPROVED\n")])
    sh.say("add numbers", "n")
    drafts = [c["prompt"] for c in sh.calls() if "SEMIPILOT DRAFT" in c["prompt"]]
    assert len(drafts) == 2 and "say what happens with text" in drafts[1]
    sh.do(lambda: sh.pilot(["y"]).drop())
    sh.agents([scope(a)], [draft(a)], ["add"], critic=[no])
    with pytest.raises(st.NeedsPerson):
        sh.say("add numbers", "y")                                                               # y is not enough here
    assert sh.current().status == "proposed" and sh.current().data["changes"][0]["objection"]


def test_scripts_send_bad_drafts_back(sh):
    a = change("add")
    untagged = draft(a)
    untagged["actions"][1]["content"] = untagged["actions"][1]["content"].replace(" [check: test_add]", "")
    stray = draft(a)
    stray["actions"] += [write("calc/evil.py", "x"), write("openspec/changes/add-add/semipilot/approval.json", "{}")]
    sh.agents([scope(a)], [untagged, stray], ["add"])
    sh.say("add numbers", "n")
    drafts = [c["prompt"] for c in sh.calls() if "SEMIPILOT DRAFT" in c["prompt"]]
    assert len(drafts) == 2 and "untagged scenario" in drafts[1]
    assert not (sh.repo / "calc/evil.py").exists()
    assert not (sh.repo / "openspec/changes/add-add/semipilot/approval.json").exists()           # only a person's yes writes it


@pytest.mark.parametrize("bad,needle", [
    (scope(change("add"), change("mul"), change("sub"), change("x"), change("y")), "at most 4"),
    (scope(change("add", risk="medium"), change("mul", risk="high")), "more than one change is medium or high"),
    (scope(change("mul", needs=["add"])), "not an earlier change"),
    (scope(change("add"), packages=["zod; rm -rf /"]), "names with an optional version"),
    (step(stdout="I think…"), "no JSON object")])
def test_an_unusable_scope_is_sent_back(sh, bad, needle):
    a = change("add")
    sh.agents([bad, scope(a)], [draft(a)], ["add"])
    sh.say("x y", "n")
    assert needle in [c["prompt"] for c in sh.calls() if "SEMIPILOT SCOPE" in c["prompt"]][1]


# ---------------------------------------------------------------- the risky change
def test_the_risky_change_goes_first_and_its_plan_is_approved_with_the_stage(sh):
    low, risky = change("add"), change("mul", risk="medium", risk_note="new table")
    sh.agents([scope(low, risky)], [draft(low, risky)], ["add", "mul"])
    code_, out = sh.say("a calculator", "y")
    assert code_ == 0, out
    assert out.index("mul two numbers") < out.index("add two numbers") and "risky: new table" in out
    assert "The plan for the risky part" in out and "1.1 Add mul; verify test_mul passes" in out
    assert len(sh.asked) == 1 and "2 of 2" in out
    plans = [c for c in sh.calls() if "Output **only** a JSON object matching" in c["prompt"] and "add-mul" in c["prompt"]]
    assert len(plans) == 1                                                                       # the approved plan is the one built


def test_a_change_that_turns_out_risky_is_left_out_not_waited_for(sh):
    a, b = change("add"), change("mul")
    sh.agents([scope(a, b)], [draft(a, b)], ["add", "mul"],
              first={on("add", PLANNER): [plan("add", ["db/migrations/1.sql"])]})
    code_, out = sh.say("a calculator", "y")
    assert code_ == 0 and "1 of 2 changes built" in out and "turned out to be risky (db/migrations/1.sql)" in out


# ---------------------------------------------------------------- hours without a person
def test_a_stuck_change_is_undone_what_needs_it_is_skipped_the_rest_is_built(sh):
    a, b, c = change("add"), change("mul", needs=["add"]), change("sub")
    sh.agents([scope(a, b, c), scope(a)], [draft(a, b, c), draft(a)], ["add", "mul", "sub"],
              first={on("add", T1): [step(actions=[code("add", ok=False)])]})
    code_, out = sh.say("a calculator", "y")
    assert code_ == 0 and "1 of 3 changes built" in out
    files = sh.files()
    assert "calc/sub.py" in files and "calc/add.py" not in files and "tests/test_add.py" not in files
    assert "calc/mul.py" not in files and "it needs add two numbers" in out
    assert not any("stuck" in f for f in files)
    body = (sh.repo / ".semipilot/runs/stage-calculator-basics-sections/mr-description.md").read_text()
    assert "Not built" in body and "add two numbers" in body.split("Not built")[1]
    sh.merge()
    code_, out = sh.say(None, "n")                                                               # it comes back in the next stage
    assert "add two numbers (left over" in out


def test_when_nothing_works_it_says_so_and_can_be_changed(sh):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"], first={"Implement \\*\\*only task": [step(actions=[code("add", ok=False)])]})
    code_, out = sh.say("add numbers", "y")
    assert code_ == 2 and "Nothing could be built" in out and not forge_calls(sh.forge_log)
    sh.agents([scope(a)], [draft(a)], ["add"])
    code_, out = sh.say(None, "y")
    assert code_ == 0 and "Last time add two numbers got stuck" in out and "1 of 1 change built" in out


def test_the_usage_limit_is_waited_out(sh):
    a = change("add")
    limit = step(exit=1, stderr=f"You've hit your session limit · resets {(dt.datetime.now() + dt.timedelta(hours=2)).strftime('%H:%M')}")
    sh.agents([scope(a)], [draft(a)], ["add"],
              first={"Implement \\*\\*only task": [limit, step(actions=[code("add")])]})
    code_, out = sh.say("add numbers", "y")
    assert code_ == 0 and "Usage limit reached" in out
    assert 110 <= len(sh.slept) <= 125 and set(sh.slept) == {60}
    assert "continues by itself" in sh.notes.read_text()


def test_a_lost_login_pauses_the_stage_and_semipilot_continues_it(sh):
    a, b = change("add"), change("mul")
    out_ = step(exit=1, stderr="HTTP 401 Unauthorized")
    sh.agents([scope(a, b)], [draft(a, b)], ["add", "mul"], first={on("mul", T1): [out_, step(actions=[code("mul")])]})
    code_, out = sh.say("a calculator", "y")
    assert code_ == 2 and "Paused" in out and "semiPilot needs you" in sh.notes.read_text()
    assert "paused" in st.status_lines(sh.repo, load_config(sh.repo))[0]
    code_, out = sh.say(None)                                                                    # no question: it was approved
    assert code_ == 0 and "2 of 2 changes built" in out
    assert sum("You are the test-writer" in c["prompt"] for c in sh.calls()) == 2                # nothing was done twice


def test_ctrl_c_pauses(sh, monkeypatch):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    real = st.Loop.stage_implement
    monkeypatch.setattr(st.Loop, "stage_implement", lambda self: (_ for _ in ()).throw(KeyboardInterrupt()))
    code_, out = sh.say("add numbers", "y")
    assert code_ == 2 and "stopped by you" in out
    monkeypatch.setattr(st.Loop, "stage_implement", real)
    assert sh.say(None)[0] == 0


def test_a_light_build_gets_the_errors_and_is_undone_when_it_never_works(sh):
    a = change("add", build="light")
    bad = step(actions=[a_test("add"), code("add", ok=False)])
    sh.agents([scope(a)], [draft(a)], first={"SEMIPILOT LIGHT BUILD": [bad, step(actions=[code("add")])]})
    code_, out = sh.say("add numbers", "y")
    assert code_ == 0, out
    builds = [c["prompt"] for c in sh.calls() if "SEMIPILOT LIGHT BUILD" in c["prompt"]]
    assert len(builds) == 2 and "check failed" in builds[1]
    assert sh.git("log", "--format=%s").count("add two numbers") >= 1


# ---------------------------------------------------------------- corrections, edits, issues
def test_a_correction_goes_into_the_open_request(sh):
    a, b = change("add"), change("mul")
    sh.agents([scope(a), scope(b)], [draft(a), draft(b)], ["add", "mul"])
    assert sh.say("a calculator", "y")[0] == 0
    code_, out = sh.say("it cannot multiply", "y", "y")
    assert code_ == 0 and "Correction to Calculator basics" in out and "1 of 1 change built" in out
    calls = forge_calls(sh.forge_log)
    assert len(calls) == 2 and "--update" in calls[1]                                            # the same request, updated
    assert "calc/mul.py" in sh.git("--git-dir", str(sh.bare), "ls-tree", "-r", "--name-only", "stage/calculator-basics")
    sh.merge()
    assert "Nothing to continue" in sh.say(None)[1]


def test_dropping_a_correction_keeps_the_stage(sh):
    a, b = change("add"), change("mul")
    sh.agents([scope(a), scope(b)], [draft(a), draft(b)], ["add", "mul"])
    sh.say("a calculator", "y")
    code_, out = sh.say("it cannot multiply", "y", "drop")
    assert code_ == 0 and sh.current().status == "open" and "calc/add.py" in sh.files()
    assert not (sh.repo / "openspec/changes/add-mul").exists()


def test_an_edit_has_no_change_and_no_specs(sh):
    (sh.repo / "README.md").write_text("Excercise\n")
    sh.commit("readme")
    ed = step(stdout="Fixed the typo.", actions=[write("README.md", "Exercise\n")])
    sh.agents([step(stdout=json.dumps({"kind": "edit", "title": "Fix a typo"}))], [], first={"SEMIPILOT EDIT": [ed]})
    code_, out = sh.say("fix the typo in the readme", "y")
    assert code_ == 0 and "+Exercise" in out and "done, all checks pass" in out and len(sh.asked) == 1
    assert not [f for f in sh.files() if f.startswith("openspec/changes/")]
    sh.merge()
    assert "merged." in sh.say(None)[1]


def test_an_edit_can_be_refused(sh):
    ed = step(actions=[write("README.md", "x\n")])
    sh.agents([step(stdout=json.dumps({"kind": "edit", "title": "Fix a typo"}))], [], first={"SEMIPILOT EDIT": [ed]})
    sh.say("fix it please", "n")
    assert not (sh.repo / "README.md").exists() and sh.git("rev-parse", "--abbrev-ref", "HEAD").strip() == "main"


def test_from_an_issue(sh, monkeypatch):
    monkeypatch.setenv("FAKE_FORGE_ISSUE", json.dumps({"iid": 34, "title": "Add numbers", "description": "Please.", "web_url": "https://x/-/issues/34"}))
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    assert sh.say("#34", "y")[0] == 0
    assert "Add numbers" in [c["prompt"] for c in sh.calls() if "SEMIPILOT SCOPE" in c["prompt"]][0]
    assert "Closes #34" in (sh.repo / ".semipilot/runs/stage-calculator-basics-sections/mr-description.md").read_text()


# ---------------------------------------------------------------- one at a time, and what stops it early
def test_one_stage_at_a_time(sh):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    sh.say("add numbers", "n")
    code_, out = sh.say("something else", "n")
    assert code_ == 3 and "--drop" in out
    sh.git("checkout", "-q", "main")
    assert "waits for your approval" in st.status_lines(sh.repo, load_config(sh.repo))[0]        # found from any branch
    assert sh.do(lambda: sh.pilot(["y"]).drop()) == 0
    assert "stage/" not in sh.git("branch")
    assert "Nothing to continue" in sh.say(None)[1]


def test_setup_problems_come_before_any_agent_call(sh):
    (sh.repo / "AGENTS.md").write_text("{{TODO: fill}}\n")
    with pytest.raises(st.StageError, match="AGENTS.md"):
        sh.say("add numbers")
    (sh.repo / "AGENTS.md").write_text("# calc\nTests: pytest\n")
    (sh.repo / "x.txt").write_text("mine")
    with pytest.raises(st.StageError, match="uncommitted changes"):
        sh.say("add numbers")
    assert not sh.calls()


def test_red_checks_are_shown_before_hours_are_spent(sh):
    (sh.repo / "tests" / "test_smoke.py").write_text("def test_smoke():\n    assert False\n")
    sh.commit("broken")
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    code_, out = sh.say("add numbers", "y", "n")
    assert code_ == 3 and "checks fail before anything is built" in out
    assert not any("You are the test-writer" in c["prompt"] for c in sh.calls())


def test_no_remote_still_finishes(tmp_path, monkeypatch):
    h = StageHarness(tmp_path)
    h.git("remote", "remove", "origin")
    a = change("add")
    h.agents([scope(a)], [draft(a)], ["add"])
    code_, out = h.say("add numbers", "y")
    assert code_ == 0 and "merge stage/calculator-basics into main yourself" in out
    h.git("checkout", "-q", "main")
    h.git("merge", "-q", "--squash", "stage/calculator-basics")
    h.git("commit", "-qm", "squashed")
    assert "Nothing to continue" in h.say(None)[1]


def test_approved_packages_are_installed(sh, monkeypatch):
    a = change("add")
    sh.agents([scope(a, packages=["zod@3"])], [draft(a)], ["add"])
    monkeypatch.setattr(st, "installer", lambda repo: [sys.executable, "-c", "import sys; open('lock','w').write(sys.argv[1])"])
    code_, out = sh.say("add numbers", "y")
    assert code_ == 0 and "New packages, installed when you approve: zod@3" in out
    assert sh.git("show", "HEAD:lock") == "zod@3"


# ---------------------------------------------------------------- the knowledge layer, without an extra call
def test_cards_are_written_in_the_task_and_checked_by_scripts(sh):
    from semipilot.kbcmd import kb_init
    kb_init(sh.repo, "repo")
    (sh.repo / "AGENTS.md").write_text("# calc\nTests: pytest\n")
    sh.commit("knowledge layer")
    a = change("add")
    card = write("docs/cards/add.md", "---\nid: repo.add\nowns: [add]\ndepends_on: []\npublic_contracts: []\ncode:\n  - calc/add.py\n"
                                      "docs: []\ninvariants: []\n---\nAdds two numbers.\n")
    sh.agents([scope(a)], [draft(a)], ["add"],
              first={"Implement \\*\\*only task": [step(actions=[code("add")]), step(actions=[card])]})
    code_, out = sh.say("add numbers", "y")
    assert code_ == 0, out
    assert "New knowledge areas: add" in out                                                     # the tag is approved with the stage
    impl = [c["prompt"] for c in sh.calls() if "Implement **only task" in c["prompt"]]
    assert len(impl) == 2 and "No card owns add" in impl[1]                                      # a missing card sends it back
    files = sh.files()
    assert "docs/cards/add.md" in files and "docs/cards/manifest.json" in files
    assert "- `add` —" in sh.git("show", "HEAD:docs/cards/_vocabulary.md")
    roles = [c["prompt"][:400] for c in sh.calls()]
    assert not any("scribe" in r for r in roles)


# ---------------------------------------------------------------- the command line
@pytest.mark.parametrize("argv,want", [
    (["let users export"], "let users export"), (["let", "users", "export"], "let users export"), (["#12"], "#12"),
    (["status"], None), (["run the tests faster"], "run the tests faster"), ([], None), (["--drop"], None)])
def test_what_is_a_request(argv, want):
    assert cli.request_text(argv, {"status", "run"}) == want


def test_one_unknown_word_is_a_typo():
    with pytest.raises(SystemExit, match="no command 'stauts'"):
        cli.request_text(["stauts"], {"status"})


def test_help_shows_the_two_lines(capsys):
    assert cli.main(["--help"]) == 0
    out = capsys.readouterr().out
    assert 'semipilot "what I want"' in out and "replan" not in out
    assert cli.main(["--help-all"]) == 0
    assert "replan" in capsys.readouterr().out


def test_without_a_terminal_it_prepares_and_waits(sh, capsys, monkeypatch):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    monkeypatch.setattr("sys.stdin", open("/dev/null"))
    assert sh.do(lambda: cli.main(["--repo", str(sh.repo), "add numbers"])) == 3
    assert "run `semipilot` in a terminal" in capsys.readouterr().out
    assert sh.say(None, "y")[0] == 0


def test_status_names_the_stage(sh, capsys):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    sh.say("add numbers", "y")
    assert cli.main(["--repo", str(sh.repo), "status"]) == 0
    out = capsys.readouterr().out
    assert "Calculator basics: waits for your review" in out and "✓ add two numbers" in out


# ---------------------------------------------------------------- when the limit resets
NOW = dt.datetime(2026, 12, 17, 14, 0, tzinfo=dt.timezone.utc)


@pytest.mark.parametrize("text,want", [
    ("You've hit your session limit · resets 3:45pm", (17, 15, 45)), ("limit reached, resets 9am (Europe/Zurich)", (18, 9, 0)),
    ("weekly limit · resets Monday 9am", (21, 9, 0)), ("try again in 2 hours 5 minutes", (17, 16, 5)), ("try again in 30 min", (17, 14, 30)),
    ("resets at 2026-12-17T18:00:00Z", (17, 18, 0)), ("quota exceeded for this billing period", None), ("resets 5", None)])
def test_quota_reset(text, want):
    t = quota_reset(text, NOW)
    assert (t and (t.day, t.hour, t.minute)) == want


# ---------------------------------------------------------------- what a person reads
@pytest.mark.parametrize("output, says", [
    ("### tests\nFF   [100%]\n====== FAILURES ======\n_____ test_a _____\n>   assert 1 == 2\nE   assert 1 == 2\n"
     "FAILED tests/test_x.py::test_a - assert 1 == 2\nFAILED tests/test_x.py::test_b - assert 3 == 4\n", "failing: test_a, test_b"),
    (" FAIL  src/history.test.ts > history > shows the newest first\nAssertionError: expected 1 to be 2", "shows the newest first"),
    ("### typecheck\nsrc/a.ts(3,1): error TS2304: Cannot find name 'x'.\nFound 1 error.", "Cannot find name 'x'"),
    ("### knowledge cards\nNo card owns volume. This is the change's last task", "No card owns volume"),
    ("", ""),
])
def test_a_failure_is_told_in_one_line(output, says):
    from semipilot.orchestrator import telling
    out = telling(output)
    assert says in out and "\n" not in out and "====" not in out


def test_a_stuck_change_says_which_test_and_the_engines_log_stays_off_the_screen(sh, capsys):
    a, b = change("add"), change("mul")
    sh.agents([scope(a, b)], [draft(a, b)], ["add"], first={
        on("mul", PLANNER): [plan("mul")], on("mul", WRITER): [step(actions=[a_test("mul")])],
        on("mul", T1): [step(actions=[code("mul", ok=False)])]})
    _, out = sh.say("a calculator", "y")
    assert "stuck, undone. mul function: failing: test_mul" in out
    screen = capsys.readouterr().out
    assert "✓ add function" in screen and "red check" not in screen and "[" not in screen
    [log] = (sh.repo / ".semipilot" / "runs").glob("stage-*.log")
    assert "red check" in log.read_text() and "add-mul: " in log.read_text()


def test_a_correction_keeps_the_knowledge_areas_of_the_stage(sh):
    from semipilot.kbcmd import kb_init
    kb_init(sh.repo)
    sh.commit("knowledge layer")
    vocab = sh.repo / "docs/cards/_vocabulary.md"
    a, b = change("add", build="light"), change("mul", build="light")
    card = lambda t: write(f"docs/cards/{t}.md", f"---\nid: repo.{t}\nowns: [{t}]\ndepends_on: []\npublic_contracts: []\ncode:\n"
                           f"  - calc/{t}.py\ndocs: []\ninvariants: []\n---\nOne. Two. Three.\n")
    sh.agents([scope(a)], [draft(a)], first={"SEMIPILOT LIGHT BUILD": [step(actions=[a_test("add"), code("add"), card("add")])]})
    code_, out = sh.say("a calculator", "y")
    assert code_ == 0 and "New knowledge areas: add" in out and "`add`" in vocab.read_text(), out
    sh.agents([scope(b)], [draft(b)], first={"SEMIPILOT LIGHT BUILD": [step(actions=[a_test("mul"), code("mul"), card("mul")])]})
    code_, out = sh.say("it must multiply too", "y", "y")
    assert code_ == 0 and "New knowledge areas: mul" in out, out
    assert "`add`" in vocab.read_text() and "`mul`" in vocab.read_text()


def test_a_later_stage_may_name_what_an_earlier_one_built(sh):
    a, b = change("add", build="light"), change("mul", build="light", needs=["add"])
    build = {on("add", "SEMIPILOT LIGHT BUILD"): [step(actions=[a_test("add"), code("add")])],
             on("mul", "SEMIPILOT LIGHT BUILD"): [step(actions=[a_test("mul"), code("mul")])]}
    sh.agents([scope(a, later=[{"title": "Multiply", "summary": "mul"}]), scope(b, title="Multiplying")], [draft(a), draft(b)], first=build)
    assert sh.say("a calculator", "y")[0] == 0
    sh.merge()
    code_, out = sh.say(None, "y", "y")
    assert code_ == 0 and "1 of 1 change built" in out, out


# ---------------------------------------------------------------- stopped before the approval (0.7.2)
def drafts(sh):
    return [c["prompt"] for c in sh.calls() if "SEMIPILOT DRAFT" in c["prompt"]]


def stopped(*a, **kw):
    raise KeyboardInterrupt


def test_stopping_during_the_review_does_not_write_the_specs_again(sh, monkeypatch):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    with monkeypatch.context() as m:
        m.setattr(st.changes_mod, "critique", stopped)
        with pytest.raises(KeyboardInterrupt):
            sh.say("add numbers")
    assert sh.current().status == "drafting" and len(drafts(sh)) == 1
    code_, out = sh.say(None, "y")
    assert code_ == 0 and "Already written down" in out and "1 of 1 change built" in out
    assert len(drafts(sh)) == 1
    assert "written" not in sh.current().data and "draft_errors" not in sh.current().data


def test_stopping_while_planning_keeps_the_specs_and_the_passed_review(sh, monkeypatch):
    a = change("add", risk="medium")
    sh.agents([scope(a)], [draft(a)], ["add"])
    with monkeypatch.context() as m:
        m.setattr(st.Pilot, "plan", stopped)
        with pytest.raises(KeyboardInterrupt):
            sh.say("add numbers")
    sh.say(None, "y")
    assert len(drafts(sh)) == 1
    assert sum("Review the OpenSpec change" in c["prompt"] for c in sh.calls()) == 1


def test_specs_that_were_edited_or_half_written_are_written_again(sh, monkeypatch):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    with monkeypatch.context() as m:
        m.setattr(st.changes_mod, "critique", stopped)
        with pytest.raises(KeyboardInterrupt):
            sh.say("add numbers")
    with open(sh.repo / "openspec/changes/add-add/proposal.md", "a") as f:
        f.write("\nMore.\n")
    sh.say(None, "y")
    assert len(drafts(sh)) == 2


def test_an_interrupted_rewrite_still_knows_the_objection(sh, monkeypatch):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"],
              critic=[step(stdout="### SPEC-CRITIC: REJECTED\nOverflow is missing\n"), step(stdout="### SPEC-CRITIC: APPROVED\n")])
    real, n = st.Pilot.write_drafts, []

    def second_stops(self, *args):
        n.append(1)
        return stopped() if len(n) == 2 else real(self, *args)
    with monkeypatch.context() as m:
        m.setattr(st.Pilot, "write_drafts", second_stops)
        with pytest.raises(KeyboardInterrupt):
            sh.say("add numbers")
    code_, out = sh.say(None, "y")
    assert code_ == 0, out
    assert len(drafts(sh)) == 2 and "Overflow is missing" in drafts(sh)[1]


def test_a_limit_that_resets_right_now_is_not_waited_out_until_tomorrow():
    text = "You've hit your 5-hour limit · resets 2pm (Europe/Zurich)"
    now = NOW.replace(hour=14, minute=1)
    assert quota_reset(text, now) - now == dt.timedelta(minutes=2)
    assert quota_reset(text, now.replace(minute=40)).day == now.day + 1


def test_the_real_usage_limit_is_waited_out(sh):
    """As Claude Code reports it: in its JSON answer, with HTTP status 429."""
    sh.cfg["harness"] = "claude"
    sh.save_cfg()
    p = sh.pilot()
    from semipilot.runner import QUOTA, classify, CallResult
    r = p.runner()
    reset = (dt.datetime.now() + dt.timedelta(hours=2)).strftime("%H:%M")
    bad = CallResult(exit_code=1, stdout="", stderr="", duration_s=0, text=f"You've hit your 5-hour limit · resets {reset} (Europe/Zurich)",
                     meta={"is_error": True, "api_error_status": 429})
    bad.kind = classify(bad, r.patterns, r.harness)
    assert bad.kind == QUOTA
    good = CallResult(exit_code=0, stdout="", stderr="", duration_s=0, text="fine")
    good.kind = "ok"
    answers = [bad, good]
    r.invoke = lambda *a, **kw: answers.pop(0)
    assert r.run("planner", "p", "x").text == "fine"
    assert 110 <= len(sh.slept) <= 125 and "Usage limit reached" in "\n".join(p.said)
    assert r.outage.transient_count == 0


# ---------------------------------------------------------------- checks that read the whole project (0.7.4)
WHOLE = """import pathlib, re, sys
bad = [f"{t}: cannot find module calc.{m}" for t in pathlib.Path("tests").glob("test_*.py")
       for m in re.findall(r"from calc\\.(\\w+) import", t.read_text()) if not pathlib.Path(f"calc/{m}.py").exists()]
print("\\n".join(bad)); sys.exit(bool(bad))
"""
T2 = "Implement \\*\\*only task T2\\*\\*"


def two_tasks(sh, t1, t2, critic=None):
    """One change, two tasks, one test file each, in a project with a check like `tsc`."""
    (sh.repo / "whole.py").write_text(WHOLE)
    sh.cfg["checks"].insert(0, {"name": "types", "cmd": f"{sys.executable} whole.py"})
    sh.save_cfg()
    sh.commit("a type check")
    sh.git("push", "-q", "origin", "main")
    a = change("add")
    spec = SPEC.format(area="add", title=a["title"], fn="add") + """
#### Scenario: mul works [check: test_mul]
- **WHEN** mul is called with 2 and 3
- **THEN** the result is right
"""
    d = "openspec/changes/add-add"
    drafted = step(stdout="DRAFTED", actions=[
        write(f"{d}/proposal.md", PROPOSAL.format(title=a["title"], area="add", risk="low", extra="")), write(f"{d}/specs/add/spec.md", spec),
        write(f"{d}/tasks.md", "# Tasks\n\n- [ ] 1.1 Add add; verify test_add passes\n- [ ] 1.2 Add mul; verify test_mul passes\n")])
    task = lambda n, fn, dep: {"id": f"T{n}", "title": f"{fn} function", "description": f"Add {fn}(a, b) to the package.",  # noqa: E731
                               "depends_on": dep, "expected_files": [f"calc/{fn}.py"], "acceptance_checks": [f"test_{fn}"], "size": "S",
                               "interfaces": [f"calc.{fn}:{fn}(a, b)"], "covers": [f"1.{n}"]}
    planned = step(stdout=json.dumps({"feature": "add-add", "tasks": [task(1, "add", []), task(2, "mul", ["T1"])]}))
    sh.agents([scope(a)], [drafted], first={PLANNER: [planned], WRITER: [step(actions=[a_test("add"), a_test("mul")])],
                                            T1: t1, T2: t2})


def asked(sh, phrase):
    return sum(phrase in c["prompt"] for c in sh.calls())


def test_tests_of_later_tasks_do_not_fail_a_whole_project_check(sh):
    two_tasks(sh, [step(actions=[code("add")])], [step(actions=[code("mul")])])
    code_, out = sh.say("add and multiply", "y")
    assert code_ == 0 and "1 of 1 change built" in out, out
    assert {"tests/test_add.py", "tests/test_mul.py", "calc/mul.py"} <= set(sh.files())
    assert asked(sh, "only task T1") == 1 and asked(sh, "only task T2") == 1
    assert not sh.git("status", "--porcelain").strip()


def test_a_type_error_of_the_task_itself_still_fails(sh):
    wrong = step(actions=[write("calc/other.py", "x = 1\n")])
    two_tasks(sh, [wrong, step(actions=[code("add")])], [step(actions=[code("mul")])])
    code_, out = sh.say("add and multiply", "y")
    assert code_ == 0, out
    assert asked(sh, "only task T1") == 2
    assert "cannot find module calc.add" in [c["prompt"] for c in sh.calls() if "only task T1" in c["prompt"]][1]


def test_a_stuck_build_goes_on_from_its_plan_tests_and_finished_tasks(sh):
    two_tasks(sh, [step(actions=[code("add")])], [step(stdout="BLOCKED: which rounding?"), step(actions=[code("mul")])])
    code_, out = sh.say("add and multiply", "y")
    assert code_ == 2 and "which rounding?" in out
    assert "calc/add.py" not in sh.files()                                                   # undone, as before
    before = {w: asked(sh, w) for w in ("SEMIPILOT DRAFT", "You are the test-writer", "only task T1")}
    planned = len([c for c in sh.calls() if "JSON object matching" in c["prompt"]])
    code_, out = sh.say(None, "n")
    assert code_ == 3 and "which rounding?" in out and "kept" in out
    code_, out = sh.say(None, "y")
    assert code_ == 0 and "1 of 1 change built" in out, out
    assert {w: asked(sh, w) for w in before} == before and asked(sh, "only task T2") == 2    # nothing was paid for twice
    assert planned == len([c for c in sh.calls() if "JSON object matching" in c["prompt"]])
    assert {"calc/add.py", "calc/mul.py"} <= set(sh.files())


def test_a_stuck_build_can_be_planned_again_or_changed(sh):
    two_tasks(sh, [step(actions=[code("add")])], [step(stdout="BLOCKED: which rounding?"), step(actions=[code("mul")])])
    sh.say("add and multiply", "y")
    code_, out = sh.say(None, "new", "y")
    assert code_ == 0 and "1 of 1 change built" in out, out
    assert asked(sh, "You are the test-writer") == 2


# ---------------------------------------------------------------- 0.9: explore first, OpenSpec's propose, tasks.md is the plan
def test_the_problem_statement_and_journey_are_read(sh):
    (sh.repo / "docs/product").mkdir(parents=True)
    (sh.repo / "docs/problem-statement.md").write_text("# Problem\nI skip sessions I don't want.\n")
    (sh.repo / "docs/product/journey.md").write_text("# Journey\nToday → log → done.\n")
    sh.commit("product docs")
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    code_, out = sh.say("a calculator", "y")
    assert code_ == 0, out
    for role in ("SEMIPILOT SCOPE", "SEMIPILOT DRAFT"):
        prompt = next(c["prompt"] for c in sh.calls() if role in c["prompt"])
        assert "`docs/problem-statement.md`" in prompt and "`docs/product/journey.md`" in prompt


def test_without_product_docs_or_exploration_nothing_is_added(sh):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    assert sh.say("a calculator", "y")[0] == 0
    prompt = next(c["prompt"] for c in sh.calls() if "SEMIPILOT SCOPE" in c["prompt"])
    assert "problem statement" not in prompt


def test_the_drafter_writes_the_way_openspec_proposes(sh):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    assert sh.say("a calculator", "y")[0] == 0
    prompt = next(c["prompt"] for c in sh.calls() if "SEMIPILOT DRAFT" in c["prompt"])
    assert 'openspec status --change "<id>" --json' in prompt and "openspec instructions <artifact-id>" in prompt
    assert "`add-add`" in prompt and "never `approval`" in prompt


def test_a_question_of_the_drafter_is_asked_and_the_draft_made_again(sh):
    a = change("add")
    sh.agents([scope(a)], [step(stdout="BLOCKED: should 2 + 3 round?"), draft(a)], ["add"])
    code_, out = sh.say("a calculator", "no rounding", "y")
    assert code_ == 0, out
    assert any("should 2 + 3 round?" in q for q in sh.asked)
    drafts = [c["prompt"] for c in sh.calls() if "SEMIPILOT DRAFT" in c["prompt"]]
    assert len(drafts) == 2 and "should 2 + 3 round? -> no rounding" in drafts[1]


def test_the_risky_plan_follows_tasks_md(sh):
    a = change("add", risk="medium")
    sh.agents([scope(a)], [draft(a)], ["add"])
    code_, out = sh.say("a calculator", "y")
    assert code_ == 0, out
    planner = next(c["prompt"] for c in sh.calls() if "Output **only** a JSON object matching" in c["prompt"])
    assert "one task per open item, in the order of `tasks.md`" in planner
    plan_md = next(sh.repo.glob(".semipilot/runs/add-add-*/implementation-plan.md")).read_text()
    assert "The plan to read is" in plan_md and "> tasks.md 1.1 Add add; verify test_add passes" in plan_md


def test_a_change_written_with_openspec_is_checked_approved_and_built(sh):
    import subprocess as sp
    sp.run(["git", "config", "user.email", "t@t"], cwd=sh.repo)
    a = change("add", risk="medium")
    d = sh.repo / "openspec/changes/add-add"                                                      # what /openspec-propose leaves: uncommitted
    (d / "specs/add").mkdir(parents=True)
    (d / ".openspec.yaml").write_text("schema: semipilot\ncreated: 2026-12-21\n")
    kw = {"title": a["title"], "area": "add", "fn": "add", "risk": "medium", "extra": ""}
    (d / "proposal.md").write_text(PROPOSAL.format(**kw))
    (d / "specs/add/spec.md").write_text(SPEC.format(**kw))
    (d / "tasks.md").write_text("# Tasks\n\n- [ ] 1.1 Add add; verify test_add passes\n")
    sh.agents([], [], ["add"])
    code_, out = sh.say("build add-add", "y")
    assert code_ == 0, out
    assert "Taking over the OpenSpec change add-add" in out and "The plan for the risky part" in out
    roles = [c["prompt"] for c in sh.calls()]
    assert not any("SEMIPILOT SCOPE" in p or "SEMIPILOT DRAFT" in p for p in roles)            # nothing re-scoped or re-written
    assert any("Review the OpenSpec change" in p for p in roles)                                  # the critic still reads it
    assert "calc/add.py" in sh.files() and sh.git("rev-parse", "--abbrev-ref", "HEAD").strip() == "stage/add-two-numbers"
    assert "openspec/specs/add/spec.md" in sh.files()


def test_a_change_with_other_uncommitted_files_is_not_taken(sh):
    d = sh.repo / "openspec/changes/add-add"
    d.mkdir(parents=True)
    (d / ".openspec.yaml").write_text("schema: semipilot\n")
    (d / "tasks.md").write_text("# Tasks\n\n- [ ] 1.1 Add add\n")
    (sh.repo / "notes.txt").write_text("mine")
    sh.agents([], [])
    with pytest.raises(st.StageError, match=r"outside the change \(notes.txt\)"):
        sh.say("add-add")


# ---------------------------------------------------------------- 0.9.5: the list only holds what is still open
def merged(sh, *stages):
    """Commit finished stages to main, oldest first: (id, changes [(id, title, status)], later titles, extra fields)."""
    for n, (sid, changes, later, extra) in enumerate(stages):
        d = sh.repo / ".semipilot" / "stages" / sid
        d.mkdir(parents=True)
        (d / "stage.json").write_text(json.dumps({
            "id": sid, "title": sid, "status": "open", "round": 1, "no": 1, "goal": sid, "follows": None, "rev": 1,
            "created": f"2026-12-{10 + n}T10:00:00+00:00", "later": [{"title": t, "summary": t} for t in later],
            "changes": [{"id": i, "title": t, "summary": t, "status": x} for i, t, x in changes], **extra}))
    sh.commit("stages")
    sh.git("push", "-q", "origin", "main")


def titles(sh):
    return [i["title"] for i in st.backlog(sh.repo)]


def test_what_was_stuck_and_then_built_is_not_left_over(sh):
    merged(sh, ("one", [("a", "Form", "stuck"), ("b", "Screen", "stuck"), ("a", "Form", "done")], [], {}),
           ("two", [("b", "Today's screen", "done")], [], {}))
    assert titles(sh) == [] and st.unfinished(sh.repo, "HEAD") is None


def test_an_entry_leaves_the_list_when_a_later_stage_takes_it_on(sh):
    merged(sh, ("one", [], ["Log sets", "Breaks", "Partners"], {}), ("two", [("x", "Logging", "done")], ["Progress"], {"covers": ["Log sets"], "dropped": ["breaks"]}))
    assert titles(sh) == ["Progress", "Partners"]


def test_an_older_stage_settles_nothing_that_was_asked_for_later(sh):
    merged(sh, ("one", [("x", "Progress", "done")], [], {"covers": ["Look"], "dropped": ["breaks"]}), ("two", [], ["Progress", "Look", "Breaks"], {}))
    assert titles(sh) == ["Progress", "Look", "Breaks"]


def test_a_dropped_leftover_is_not_offered_as_next(sh):
    merged(sh, ("old", [], ["Partners"], {}), ("new", [("a", "Form", "stuck")], [], {}))
    assert st.unfinished(sh.repo, "HEAD").id == "new"
    assert st.dismiss(sh.repo, "Form")
    assert st.unfinished(sh.repo, "HEAD").id == "old"


def test_a_new_request_sees_the_list_and_says_what_it_settles(sh):
    merged(sh, ("one", [], ["Adding numbers", "Divide", "Old idea"], {}))
    st.dismiss(sh.repo, "Old idea")
    a = change("add")
    sh.agents([scope(a, covers=["Sums"]), scope(a, covers=["adding numbers"])], [draft(a)], ["add"])
    code_, out = sh.say("a calculator", "y")
    asked = [c["prompt"] for c in sh.calls() if "SEMIPILOT SCOPE" in c["prompt"]]
    assert code_ == 0 and "- Adding numbers: Adding numbers" in asked[0] and "Old idea" not in asked[0]
    assert len(asked) == 2 and "not on it: Sums" in asked[1]                                      # a made-up title is sent back
    assert "Takes off the list: Adding numbers" in out
    assert titles(sh) == ["Divide"]
    sh.merge()
    sh.git("checkout", "-q", "main")
    assert "Adding numbers" in titles(sh)                                                         # not merged here yet
    sh.git("pull", "-q")
    (sh.repo / ".semipilot/runs/dismissed.json").unlink()                                         # a colleague's computer
    assert titles(sh) == ["Divide"]


def test_a_request_cannot_flood_the_list(sh):
    a = change("add")
    sh.agents([scope(a, later=[{"title": f"Idea {n}"} for n in range(9)]), scope(a, later=[{"title": "The rest of the journey"}])], [draft(a)], ["add"])
    assert sh.say("everything in the journey", "y")[0] == 0
    asked = [c["prompt"] for c in sh.calls() if "SEMIPILOT SCOPE" in c["prompt"]]
    assert len(asked) == 2 and "9 entries in `later`: at most 5" in asked[1]
    assert [l["title"] for l in sh.current().later] == ["The rest of the journey"]


def test_the_next_stage_is_not_told_that_its_own_items_are_listed(sh):
    merged(sh, ("one", [], ["Multiply"], {}))
    b = change("mul")
    sh.agents([scope(b)], [draft(b)], ["mul"])
    assert sh.say(None, "y", "y")[0] == 0
    prompt = [c["prompt"] for c in sh.calls() if "SEMIPILOT SCOPE" in c["prompt"]][0]
    assert "(nothing)" in prompt.split("## Already on the list")[1].split("## Answers")[0]


def test_a_change_from_openspec_takes_its_entries_off_the_list(sh):
    merged(sh, ("one", [], ["Log today's sets", "Add two numbers", "Progress"], {}))
    d = sh.repo / "openspec/changes/add-add"
    (d / "specs/add").mkdir(parents=True)
    (d / ".openspec.yaml").write_text("schema: semipilot\ncreated: 2026-12-21\n")
    kw = {"title": "Add two numbers", "area": "add", "fn": "add", "risk": "low",
          "extra": "\nTakes off the list: log today's sets; something unknown\n"}
    (d / "proposal.md").write_text(PROPOSAL.format(**kw))
    (d / "specs/add/spec.md").write_text(SPEC.format(**kw))
    (d / "tasks.md").write_text("# Tasks\n\n- [ ] 1.1 Add add; verify test_add passes\n")
    sh.agents([], [], ["add"])
    code_, out = sh.say("add-add", "y")
    assert code_ == 0, out
    assert "Takes off the list: Log today's sets; Add two numbers" in out                         # named, and by its own title
    assert "Takes off" not in sh.current().data["changes"][0]["risk_note"]
    assert titles(sh) == ["Progress"]


# ---------------------------------------------------------------- 0.9.6: tests of several tasks in one file
def lazy(fn):
    """A test that only fails when it runs, like a UI test in a shared file."""
    return f"\ndef test_{fn}():\n    from calc.{fn} import {fn}\n    assert {fn}(2, 3) == {OPS[fn][1]}\n"


SMOKE = "def test_smoke():\n    import calc\n"
SPLIT = "not one file per task"


def shared_tests(sh, monkeypatch, *writes, whole=False, t1=None, t2=None, answers=("y",)):
    """two_tasks, but the test-writer writes this. `whole`: the check runs every test, not only the task's files."""
    real = sh.agents

    def agents(*a, first=None, **kw):
        return real(*a, first={**first, WRITER: [step(actions=w) for w in writes]}, **kw)
    monkeypatch.setattr(sh, "agents", agents)
    if whole:
        sh.cfg["checks"][-1]["cmd"] = sh.cfg["checks"][-1]["cmd"].replace("{task_tests}", "").strip()
    two_tasks(sh, t1 or [step(actions=[code("add")])], t2 or [step(actions=[code("mul")])])
    return sh.say("add and multiply", *answers)


def test_tests_of_two_tasks_in_one_new_file_are_split_first(sh, monkeypatch):
    code_, out = shared_tests(sh, monkeypatch, [write("tests/test_app.py", lazy("add") + lazy("mul"))],
                              [write("tests/test_app.py", lazy("add")), write("tests/test_app_mul.py", lazy("mul"))])
    assert code_ == 0 and "1 of 1 change built" in out, out
    again = [c["prompt"] for c in sh.calls() if SPLIT in c["prompt"]]
    assert len(again) == 1 and "`tests/test_app.py`: T1 has test_add; T2 has test_mul" in again[0]
    assert asked(sh, "only task T1") == 1 and asked(sh, "only task T2") == 1 and asked(sh, "You are the test-fixer") == 0


def test_a_shared_new_file_that_stays_shared_stops_before_any_code(sh, monkeypatch):
    both = [write("tests/test_app.py", lazy("add") + lazy("mul"))]
    code_, out = shared_tests(sh, monkeypatch, both, both)
    assert code_ == 2 and "holds the tests of T1 and T2" in out, out
    assert asked(sh, "only task T1") == 0


def test_an_old_test_file_with_a_later_tasks_test_is_checked_as_it_was(sh, monkeypatch):
    """T1 has to pass the whole suite: with the old file in it, without T2's new test."""
    code_, out = shared_tests(sh, monkeypatch, [a_test("add"), write("tests/test_smoke.py", SMOKE + lazy("mul"))], whole=True)
    assert code_ == 0 and "1 of 1 change built" in out, out
    assert asked(sh, SPLIT) == 0 and asked(sh, "only task T1") == 1 and asked(sh, "only task T2") == 1
    assert "test_mul" in sh.git("show", "HEAD:tests/test_smoke.py")                          # the new version is what is committed
    assert not sh.git("status", "--porcelain").strip()


def test_the_old_tests_still_count_while_a_later_tasks_version_waits(sh, monkeypatch):
    breaks = step(actions=[code("add"), write("calc/__init__.py", "raise RuntimeError('broken')\n")])
    code_, out = shared_tests(sh, monkeypatch, [a_test("add"), write("tests/test_smoke.py", SMOKE + lazy("mul"))], whole=True,
                              t1=[breaks, step(actions=[code("add"), write("calc/__init__.py", "")])])
    assert code_ == 0, out
    assert asked(sh, "only task T1") == 2


def test_an_old_file_two_tasks_have_to_change_waits_for_the_last_one(sh, monkeypatch):
    old = [write("tests/test_smoke.py", SMOKE + lazy("add") + lazy("mul"))]
    code_, out = shared_tests(sh, monkeypatch, old, old, whole=True)
    assert code_ == 0 and "1 of 1 change built" in out, out
    assert asked(sh, SPLIT) == 1 and asked(sh, "only task T1") == 1
    assert any("its new tests ran only when the last of them was built" in w for w in
               json.loads(next(sh.repo.glob(".semipilot/runs/add-add-*/implementation-progress.json")).read_text())["warnings"])


def test_a_wrong_last_task_still_fails_on_a_file_that_waited(sh, monkeypatch):
    old = [write("tests/test_smoke.py", SMOKE + lazy("add") + lazy("mul"))]
    code_, out = shared_tests(sh, monkeypatch, old, old, whole=True, t2=[step(actions=[code("mul", ok=False)]), step(actions=[code("mul")])])
    assert code_ == 0, out
    assert asked(sh, "only task T2") == 2


def test_an_old_test_that_was_changed_for_two_tasks_does_not_block_the_first(sh, monkeypatch):
    """Neither version of the file holds for T1: the old one asserts what T1 changes, the new one tests T2."""
    (sh.repo / "tests/test_none.py").write_text("def test_no_add():\n    import pathlib\n    assert not pathlib.Path('calc/add.py').exists()\n")
    sh.commit("an old test T1 makes wrong")
    new = [write("tests/test_none.py", lazy("add") + lazy("mul"))]
    code_, out = shared_tests(sh, monkeypatch, new, new, whole=True)
    assert code_ == 0 and "1 of 1 change built" in out, out
    assert asked(sh, "only task T1") == 1


def test_a_build_of_an_older_version_with_one_shared_file_goes_on(sh, monkeypatch):
    """Its tests are locked already, and the shared file is the only test file there is."""
    sh.git("rm", "-q", "tests/test_smoke.py")
    sh.commit("no tests yet")
    monkeypatch.setattr("semipilot.orchestrator.Loop.shared_test_files", lambda self: {})
    code_, out = shared_tests(sh, monkeypatch, [write("tests/test_app.py", lazy("add") + lazy("mul"))], answers=("y", "y"))
    assert code_ == 0 and "1 of 1 change built" in out, out
    assert asked(sh, "only task T1") == 1 and asked(sh, "only task T2") == 1


# ---------------------------------------------------------------- 0.9.6: skills of another version
def test_old_skills_are_named_in_status_and_in_the_chat(sh, capsys):
    from semipilot import chat
    from semipilot.skills_pack import outdated
    assert outdated(sh.repo) == "" and "Update needed" not in str(chat.look(sh.repo))
    d = sh.repo / ".claude/skills/semipilot"
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text('---\nname: semipilot\nmetadata:\n  version: "0.9.1"\n---\n')
    said = chat.look(sh.repo)
    assert "Update needed" in said["show"] and "0.9.1" in said["show"] and "semipilot init --harness claude" in said["show"]
    (d / "SKILL.md").write_text('---\nname: semipilot\nmetadata:\n  version: "99.0"\n---\n')
    assert "update semipilot" in outdated(sh.repo)


# ---------------------------------------------------------------- 0.10.0: findings, scratch tests, the repair at the end
FOUND = {**REVIEW_OK, "verdict": "ship_with_notes", "findings": [
    {"severity": "minor", "file": "calc/add.py", "line": 1, "note": "No docstring."},
    {"severity": "major", "file": "calc/add.py", "line": 2, "note": "Text is joined, not added.", "suggestion": "Refuse text."}]}


def reviewed(sh, *more):
    a, b = change("add"), change("mul")
    sh.agents([scope(a), *(more or [scope(b)])], [draft(a), draft(b)], ["add", "mul"],
              first={"You are the reviewer": [step(stdout=json.dumps(FOUND)), step(stdout=json.dumps(REVIEW_OK))]})
    return sh.say("a calculator", "y")


def test_every_finding_is_shown_and_the_picked_ones_become_a_correction(sh):
    from semipilot import chatshow
    code_, out = reviewed(sh)
    assert code_ == 0 and "1. Major: Text is joined, not added. (`calc/add.py` line 2)" in out and "2. Minor: No docstring." in out, out
    p = sh.pilot()
    p.s = p.active()
    shown = chatshow.add({"state": "review", **p.review_data()})
    assert "2. Minor: No docstring. (`calc/add.py` line 1)" in shown["show"] and shown["choices"][0] == "Fix these first"

    with pytest.raises(st.StageError, match="no finding 7"):
        sh.pilot().request("fix 1 7")
    code_, out = sh.say("fix 1", "y")                                                        # picked already: only the approval is asked
    assert code_ == 0 and "Correction to" in out, out
    asked_for = [c["prompt"] for c in sh.calls() if "SEMIPILOT SCOPE" in c["prompt"]][-1]
    assert "Text is joined, not added." in asked_for and "Refuse text." in asked_for and "No docstring" not in asked_for
    p = sh.pilot()
    p.s = p.active()
    data = p.review_data()
    assert [f["note"] for f in data["findings"]] == ["No docstring."] and data["sent_back"] == 1
    assert chatshow.add({"state": "review", **data})["choices"][0] == "It's merged"            # only a small one is left
    assert len(forge_calls(sh.forge_log)) == 2                                                # the same request


def test_a_dropped_fix_opens_the_findings_again(sh):
    reviewed(sh)
    assert sh.say("fix all", "drop")[0] == 0
    p = sh.pilot()
    p.s = p.active()
    assert len(p.findings()) == 2 and p.review_data()["sent_back"] == 0


def test_a_review_without_findings_looks_as_before():
    from semipilot import chatshow
    out = chatshow.add({"state": "review", "title": "T", "built": [], "branch": "b", "base": "main", "findings": []})
    assert out["choices"] == ["It's merged", "Change something"] and "reviewer found" not in out["show"]


def one(sh, tests, builds, final=(), extra=()):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"], first={WRITER: [step(actions=tests)], T1: builds, "Every task of this change is built": list(final)})
    return sh.say("a calculator", "y", *extra)


def test_a_test_that_belongs_to_no_scenario_is_removed_before_the_lock(sh):
    trial = write("tests/zz_scratch/test_trial.py", "def test_trial():\n    assert False\n")
    helper = write("tests/helper_test.py", "def numbers():\n    return 2, 3\n")
    code_, out = one(sh, [a_test("add"), trial, helper], [step(actions=[code("add")])])
    assert code_ == 0, out
    assert "tests/zz_scratch/test_trial.py" not in sh.files() and not (sh.repo / "tests/zz_scratch").exists()
    writer = next(c["prompt"] for c in sh.calls() if WRITER in c["prompt"])
    assert ".semipilot/runs/scratch/" in writer and not (sh.repo / ".semipilot/runs/scratch").exists()


SUITE = f"{sys.executable} suite.py"


def last_run_fails(sh):
    """A check that is only complete in the full run: it needs the file `fine` once the code is there."""
    (sh.repo / "suite.py").write_text("import pathlib, sys\nn = pathlib.Path('calc/add.py')\n"
                                      "ok = not n.exists() or 'LATE' not in n.read_text() or not pathlib.Path('.semipilot/runs/last').exists()\n"
                                      "sys.exit(0 if ok else 'an old rule is broken')\n")
    sh.cfg["checks"].append({"name": "suite", "cmd": SUITE})
    sh.save_cfg()
    sh.commit("a check")
    sh.git("push", "-q", "origin", "main")


LATE = write("calc/add.py", "LATE = 1\n\n\ndef add(a, b):\n    return a + b\n")


@pytest.fixture
def late(sh, monkeypatch):
    last_run_fails(sh)
    from semipilot.orchestrator import Loop
    real = Loop.final_checks
    def final(self):
        (self.repo / ".semipilot/runs/last").write_text("")
        try:
            return real(self)
        finally:
            (self.repo / ".semipilot/runs/last").unlink()
    monkeypatch.setattr(Loop, "final_checks", final)
    return sh


def test_a_finished_build_gets_one_repair_before_it_is_undone(late):
    sh = late
    code_, out = one(sh, [a_test("add")], [step(actions=[LATE])],
                     [step(stdout="REPAIRED: LATE broke the old rule, removed it", actions=[code("add")])])
    assert code_ == 0 and "1 of 1 change built" in out, out
    assert "LATE" not in sh.git("show", "HEAD:calc/add.py")
    assert "an old rule is broken" in next(c["prompt"] for c in sh.calls() if "Every task of this change is built" in c["prompt"])
    assert "repaired in" in (next(sh.repo.glob(".semipilot/runs/stage-*-sections/*.md")).read_text()
                             + "".join(p.read_text() for p in sh.repo.glob(".semipilot/runs/*/report.md")))


def test_a_repair_that_does_not_work_keeps_the_work_on_a_branch(late):
    sh = late
    code_, out = one(sh, [a_test("add")], [step(actions=[LATE])],
                     [step(stdout="GIVE UP: the old rule says the opposite", actions=[write("tests/test_smoke.py", "def test_x():\n    pass\n")])])
    assert code_ == 2 and "A repair did not work: the old rule says the opposite" in out and "on the branch kept/" in out, out
    kept = next(b.strip(" *") for b in sh.git("branch").splitlines() if "kept/" in b)
    assert "LATE" in sh.git("show", f"{kept}:calc/add.py") and "def test_x" not in sh.git("show", f"{kept}:tests/test_smoke.py")
    assert "calc/add.py" not in sh.files() and not sh.git("status", "--porcelain").strip()


def test_the_repair_cannot_touch_an_older_test(late):
    sh = late
    weaker = write("suite.py", "")
    code_, out = one(sh, [a_test("add")], [step(actions=[LATE])], [step(stdout="REPAIRED: made the check easier", actions=[weaker])])
    assert code_ == 2 and "A repair did not work" in out, out
    assert "old rule" in sh.git("show", "HEAD:suite.py")


# ---------------------------------------------------------------- 0.10.0: pictures of the screens, shorter specs
def with_screens(sh, script, when="**/*.py", timeout=60):
    (sh.repo / "shots.py").write_text(script)
    (sh.repo / "docs/product/look").mkdir(parents=True)
    (sh.repo / "docs/product/look/today.png").write_text("how it should look")
    (sh.repo / "docs/product/look/today.html").write_text("<p>x</p>")
    sh.cfg["screens"] = {"command": f"{sys.executable} shots.py", "when": [when], "timeout_seconds": timeout}
    sh.save_cfg()
    sh.commit("screens")
    sh.git("push", "-q", "origin", "main")
    return one(sh, [a_test("add")], [step(actions=[code("add")])])


SHOTS = """import os, pathlib, subprocess, sys
out = pathlib.Path(os.environ["SEMIPILOT_SCREENS"])
(out / "Today.png").write_text("built")
(out / "goals.png").write_text("built")
pathlib.Path("left.txt").write_text("x")
subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
"""


def test_the_finished_screens_are_shown_next_to_their_references(sh):
    from semipilot import chatshow
    t0 = time.monotonic()
    code_, out = with_screens(sh, SHOTS)
    assert code_ == 0 and "Look at the 2 screen(s) before you merge" in out and time.monotonic() - t0 < 60, out
    p = sh.pilot()
    p.s = p.active()
    data = p.review_data()
    assert [(x["name"], x["reference"]) for x in data["screens"]["shots"]] == [("Today", "docs/product/look/today.png"), ("goals", "")]
    page = (sh.repo / data["screens"]["page"]).read_text()
    assert page.count("<img") == 3 and "How it should look" in page
    assert "compare.html" in chatshow.add({"state": "review", **data})["show"]
    assert not sh.git("status", "--porcelain").strip() and "left.txt" not in sh.files()
    for who in ("SEMIPILOT SCOPE", "SEMIPILOT DRAFT", "only task T1"):
        assert "docs/product/look/today.png" in next(c["prompt"] for c in sh.calls() if who in c["prompt"]), who


@pytest.mark.parametrize("script, timeout, why", [("import sys; sys.exit('no browser')", 60, "failed: no browser"),
                                                  ("import time; time.sleep(60)", 1, "took longer than 1 seconds"), ("", 60, "wrote no picture")])
def test_pictures_that_fail_stop_nothing(sh, script, timeout, why):
    code_, out = with_screens(sh, script, timeout=timeout)
    assert code_ == 0 and why in out and "Review it, merge it" in out, out


def test_no_pictures_when_nothing_visible_changed(sh):
    code_, out = with_screens(sh, SHOTS, when="**/*.tsx")
    assert code_ == 0 and "pictures" not in out.lower() and "screen(s)" not in out


def long_draft(why=""):
    d = "openspec/changes/add-add"
    spec = SPEC.format(area="add", title="add two numbers", fn="add") + "".join(
        f"\n#### Scenario: case {i} works [check: test_case_{i}]\n- **WHEN** it is called\n- **THEN** it works\n" for i in range(14))
    return step(stdout="DRAFTED", actions=[
        write(f"{d}/proposal.md", PROPOSAL.format(title="add two numbers", area="add", risk="low", extra="") + why), write(f"{d}/specs/add/spec.md", spec),
        write(f"{d}/tasks.md", "# Tasks\n\n- [ ] 1.1 Add add; verify test_add passes\n")])


def drafts_asked(sh):
    return [c["prompt"] for c in sh.calls() if "SEMIPILOT DRAFT" in c["prompt"]]


def test_long_specs_of_a_small_change_are_shortened_once(sh):
    a = change("add")
    sh.agents([scope(a)], [long_draft(), draft(a)], ["add"])
    code_, out = sh.say("a calculator", "y")
    assert code_ == 0 and "Shortening them" in out and "a lot for a low risk" not in out, out
    asked_ = drafts_asked(sh)
    assert len(asked_) == 2 and "15 new scenarios" in asked_[1] and "At most 12 new scenarios" in asked_[0]


@pytest.mark.parametrize("why, calls, said", [("\nMore scenarios: every case is a law.\n", 1, "every case is a law"), ("", 2, "it gives no reason")])
def test_specs_that_stay_long_are_proposed_with_the_reason(sh, why, calls, said):
    sh.agents([scope(change("add"))], [long_draft(why), long_draft(why)], ["add"])
    with pytest.raises(st.NeedsPerson):
        sh.say("a calculator")
    assert len(drafts_asked(sh)) == calls
    p = sh.pilot()
    p.s = p.active()
    assert "15 new scenarios" in "\n".join(p.proposal()) and said in p.proposal_data([])["changes"][0]["many_scenarios"]
