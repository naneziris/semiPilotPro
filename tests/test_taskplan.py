"""0.9.9: tasks.md is the plan, wrong locked tests are repaired, tests outlive a changed spec, and little stays in the project."""
import json

import pytest

from conftest import CHANGE_TASKS, FEATURE, MUL_OK, TEST_FILE_GOOD, TEST_FILE_MUL, step, write
from semipilot import experiments, metrics, record, taskplan
from semipilot import openspec as osm
from test_stage import change, code, draft, scope, sh, two_tasks  # noqa: F401

TASKS = """# Tasks

## 1. Arithmetic

- [ ] 1.1 Add the add function (design.md, decision 1). It takes two integers
  and returns their sum.
  - it never rounds
  - Files: `calc/__init__.py`, `calc/add.py`, `tests/test_calc.py`
  - Checks: `test_add`
  - Creates: `calc.add:add(a: int, b: int) -> int`
- [ ] 1.2 Add the mul function; verify test_mul passes
  - Files: `calc/mul.py`
  - Checks: `test_mul`
"""


def with_plan(h, tasks=TASKS):
    (h.change_dir / "tasks.md").write_text(tasks)
    h.approve()
    h.git("add", "-A")
    h.git("commit", "-q", "--allow-empty", "-m", "tasks.md is the plan")


def planners(h):
    return [c for c in h.calls() if "JSON object matching" in c["prompt"] or "critic" in c["prompt"][:400].lower()]


# ---------------------------------------------------------------- reading the list
def items(tmp_path, text):
    d = tmp_path / "openspec/changes/x"
    d.mkdir(parents=True)
    (d / "tasks.md").write_text(text)
    return osm.Change(tmp_path, "x", d).task_items()


def test_the_list_becomes_a_plan(tmp_path):
    plan, errors = taskplan.from_items("x", items(tmp_path, TASKS), ["**/test_*.py"])
    a, b = plan["tasks"]
    assert errors == []
    assert a["title"] == "Add the add function" and "returns their sum" in a["description"] and "never rounds" in a["description"]
    assert "Files" not in a["description"]
    assert a["expected_files"] == ["calc/__init__.py", "calc/add.py"]                        # the test-writer owns the tests
    assert a["interfaces"] == ["calc.add:add(a: int, b: int) -> int"] and a["covers"] == ["1.1"]
    assert b["depends_on"] == ["T1"] and "interfaces" not in b


def test_needs_done_items_and_long_lines(tmp_path):
    got = items(tmp_path, "- [x] 1.1 Done before\n- [ ] 1.2 First\n  - Files: `a.py`,\n    `b.py`\n  - Checks: t_a\n"
                          "- [ ] 1.3 Second\n  - **Files:** c.py, d.py\n  - Checks: t_b, t_c\n  - Needs: none\n"
                          "- [ ] 1.4 Third\n  - Files: `e.py`\n  - Checks: `[check: t_d]`\n  - Needs: 1.1, 1.2\n")
    plan, errors = taskplan.from_items("x", got)
    assert errors == []
    assert [t["expected_files"] for t in plan["tasks"]] == [["a.py", "b.py"], ["c.py", "d.py"], ["e.py"]]
    assert [t["acceptance_checks"] for t in plan["tasks"]] == [["t_a"], ["t_b", "t_c"], ["t_d"]]
    assert [t["depends_on"] for t in plan["tasks"]] == [[], [], ["T1"]]


def test_a_template_nobody_filled_in_is_no_plan(tmp_path):
    from semipilot.initcmd import schema_source
    _, errors = taskplan.from_items("x", items(tmp_path, (schema_source() / "templates/tasks.md").read_text()))
    assert any("no `Files:`" in e for e in errors)


# ---------------------------------------------------------------- the build
def test_no_planner_when_tasks_md_is_the_plan(hs):
    hs.scenario()
    with_plan(hs)
    _, reason = hs.run(skip_questions=True)
    assert reason == "completed", hs.progress()["stop_detail"]
    assert planners(hs) == []
    assert not (hs.feat / "implementation-plan.md").exists() and hs.ticks() == ["1.1", "1.2"]
    task = next(c["prompt"] for c in hs.calls() if "only task T1" in c["prompt"])
    assert "never rounds" in task


@pytest.mark.parametrize("tasks", [
    CHANGE_TASKS,                                                                    # written before 0.9.9
    TASKS.replace("  - Checks: `test_mul`\n", ""),                                   # incomplete
    TASKS.replace("`test_mul`", "`test_div`"),                                       # a ref the specs do not have
    TASKS.replace("`calc/mul.py`", ", ".join(f"`calc/m{i}.py`" for i in range(12)))])  # too many files
def test_the_planner_comes_back_when_the_list_is_not_enough(hsc, tasks):
    hsc.scenario()
    with_plan(hsc, tasks)
    _, reason = hsc.run(skip_questions=True)
    assert reason == "completed"
    assert planners(hsc) and (hsc.feat / "implementation-plan.md").exists()


def test_the_planner_can_be_switched_on_again(hsc):
    hsc.scenario()
    with_plan(hsc)
    hsc.cfg["openspec"]["plan_from_tasks"] = False
    assert hsc.run(skip_questions=True)[1] == "completed" and planners(hsc)


def test_a_risky_change_still_waits_for_approval(hsc):
    hsc.scenario()
    hsc.set_spec(risk="medium")
    with_plan(hsc)
    _, reason = hsc.run(skip_questions=True)
    assert reason == "plan_approval" and "tasks.md" in hsc.progress()["stop_detail"] and planners(hsc) == []


# ---------------------------------------------------------------- a locked test that is wrong
WRONG = TEST_FILE_MUL.replace("== 6", "== 7")
REPAIR = "You judge a claim about a locked acceptance test"
CLAIM = "BLOCKED: tests/test_mul.py line 4 expects 7, but the scenario says 6"


def wrong_test(h, repair, t2=None):
    h.scenario(test_writer=[step(actions=[write("tests/test_calc.py", TEST_FILE_GOOD), write("tests/test_mul.py", WRONG)])],
               implementer_t2=t2 or [step(stdout=CLAIM), step(actions=[write("calc/mul.py", MUL_OK)])], extra={REPAIR: [repair]})
    with_plan(h)
    return h.run(skip_questions=True)[1]


def test_a_wrong_locked_test_is_repaired_and_the_build_goes_on(hs):
    reason = wrong_test(hs, step(stdout="REPAIRED: it expected 7, the scenario says 6", actions=[write("tests/test_mul.py", TEST_FILE_MUL)]))
    assert reason == "completed", hs.task("T2")
    p = hs.progress()
    assert hs.task("T2")["attempts"] == 1                                                   # asking cost no attempt
    assert p["test_repairs"][0]["files"] == ["tests/test_mul.py"] and "correct a wrong locked test" in hs.log()
    assert "it expected 7" in hs.report()
    assert hs.git("status", "--porcelain").strip() == ""
    assert "== 6" in (hs.repo / "tests/test_mul.py").read_text()


@pytest.mark.parametrize("repair", [
    step(stdout="KEEP: the scenario demands it"),
    step(stdout="KEEP: no", actions=[write("tests/test_mul.py", TEST_FILE_MUL)]),                              # says no, edits anyway
    step(stdout="REPAIRED: removed it", actions=[write("tests/test_mul.py", "def test_other():\n    pass\n")]),  # the test is gone
    step(stdout="REPAIRED: wrote the code", actions=[write("calc/mul.py", "x = 1\n")])])                       # not its job
def test_a_test_that_is_right_stays_and_the_question_goes_to_the_person(hsc, repair):
    assert wrong_test(hsc, repair) == "completed_with_blocked"
    assert "expects 7" in hsc.task("T2")["blocked_reason"] and hsc.progress().get("test_repairs") == []
    assert (hsc.repo / "tests/test_mul.py").read_text() == WRONG and not (hsc.repo / "calc/mul.py").exists()


def test_a_retry_after_the_repair_keeps_the_repaired_test(hsc):
    ok = step(stdout="REPAIRED: 6", actions=[write("tests/test_mul.py", TEST_FILE_MUL)])
    bad = step(actions=[write("calc/mul.py", "def mul(a, b):\n    return 0\n")])
    cheat = step(actions=[write("tests/test_mul.py", "def test_mul():\n    pass\n")])
    assert wrong_test(hsc, ok, [step(stdout=CLAIM), bad, cheat, step(actions=[write("calc/mul.py", MUL_OK)])]) == "completed"
    assert (hsc.repo / "tests/test_mul.py").read_text() == TEST_FILE_MUL


def test_a_question_that_names_no_test_goes_straight_to_the_person(hsc):
    assert wrong_test(hsc, step(stdout="REPAIRED: x"), [step(stdout="BLOCKED: which rounding?")]) == "completed_with_blocked"
    assert not [c for c in hsc.calls() if REPAIR in c["prompt"]]


# ---------------------------------------------------------------- tests outlive a changed spec
def test_the_tests_of_a_stuck_try_come_back_after_the_spec_changed(sh):
    two_tasks(sh, [step(actions=[code("add")])], [step(stdout="BLOCKED: which rounding?"), step(actions=[code("mul")])])
    assert sh.say("add and multiply", "y")[0] == 2
    scenario = json.loads(sh.scenario_path.read_text())
    key = next(k for k in scenario["responses"] if "DRAFT" in k)
    first = scenario["responses"][key][-1]
    again = json.loads(json.dumps(first))
    spec = next(a for a in again["actions"] if a["write"].endswith("spec.md"))
    spec["content"] = spec["content"].replace("mul is called with 2 and 3", "mul is called with two integers")
    scenario["responses"][key] = [first, again]
    wkey = next(k for k in scenario["responses"] if "test-writer" in k)
    scenario["responses"][wkey] = [scenario["responses"][wkey][0], step()]                  # the second time it writes nothing
    sh.scenario_path.write_text(json.dumps(scenario))
    code_, out = sh.say(None, "never round", "y")
    assert code_ == 0 and "1 of 1 change built" in out, out
    prompt = [c["prompt"] for c in sh.calls() if "You are the test-writer" in c["prompt"]][1]
    assert "Most of the tests exist already" in prompt and "- `tests/test_add.py`" in prompt
    assert "did not change: `test_add`." in prompt and "Changed: `test_mul`." in prompt and "which rounding?" in prompt
    assert {"tests/test_add.py", "tests/test_mul.py"} <= set(sh.files())
    assert not sh.git("for-each-ref", "refs/semipilot/kept/").strip()


def test_a_test_file_somebody_changed_since_is_not_overwritten(hsc):
    hsc.scenario()
    with_plan(hsc)
    loop, _ = hsc.run(skip_questions=True)
    hsc.git("update-ref", f"refs/semipilot/kept/{FEATURE}", "HEAD")
    hsc.git("checkout", "-q", "main")
    (hsc.repo / "tests").mkdir(exist_ok=True)
    (hsc.repo / "tests/test_mul.py").write_text("# mine\n")
    text = hsc.do(loop.bring_back_tests)
    assert "tests/test_calc.py" in text and "- `tests/test_mul.py`" not in text
    assert (hsc.repo / "tests/test_mul.py").read_text() == "# mine\n"


# ---------------------------------------------------------------- what stays in the project
def test_a_finished_stage_leaves_a_short_record(sh):
    a, b = change("add"), change("mul")
    sh.agents([scope(a, b)], [draft(a, b)], ["add", "mul"])
    code_, out = sh.say("a calculator", "y")
    assert code_ == 0, out
    left = [f for f in sh.files() if "/semipilot/" in f and "/archive/" in f]
    assert {f.rsplit("/", 1)[1] for f in left} <= {"approval.json", "critique.md", "record.json", "verification.json", "decisions.md"}, left
    recs = [f for f in left if f.endswith("record.json")]
    assert len(recs) == 2
    text = sh.git("show", f"HEAD:{recs[0]}")
    r = json.loads(text)
    assert len(text.splitlines()) < 45 and r["stop_reason"] == "completed" and r["tasks"][0]["category"] and r["tests"]
    stage = sh.git("show", "HEAD:.semipilot/stages/calculator-basics/stage.json")
    assert json.loads(stage)["changes"] and len(stage.splitlines()) < 45
    # the numbers are still there, and the report on this computer
    rows = metrics.collect(sh.repo)
    assert {x["feature"] for x in rows} == {"add-add", "add-mul"}
    for x in rows:
        kept = next((sh.repo / ".semipilot/runs").glob(f"{x['feature']}-*/implementation-progress.json"))
        assert x == metrics.feature_row(json.loads(kept.read_text()))
    assert experiments.by_category(sh.repo, sh.cfg)["table"] and experiments.reviewer_record(sh.repo)["runs"] == 2
    assert len(experiments.features(sh.repo)) == 2
    rep = record.report(sh.repo, osm.archived_dir(sh.repo, "add-add") / "semipilot")
    assert rep and "add" in rep.read_text()


def test_the_record_can_be_switched_off(sh):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"])
    sh.cfg["openspec"]["tidy_on_archive"] = False
    sh.save_cfg()
    sh.commit("keep it all")
    sh.git("push", "-q", "origin", "main")
    assert sh.say("a calculator", "y")[0] == 0
    assert any(f.endswith("implementation-progress.json") for f in sh.files())


def test_dump_is_plain_json():
    for d in ({}, {"a": [], "b": {}, "c": [1, 2], "d": [{"x": 1}, {"y": "ü\n"}], "e": None}):
        assert json.loads(record.dump(d)) == d
