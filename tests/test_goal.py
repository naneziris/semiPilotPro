"""0.6: goals — the split, its approval, and the scheduler that runs changes side by side in worktrees."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import FEATURE, OpenSpecHarness
from semipilot import goal as gm
from semipilot import openspec as osm
from semipilot.config import Layout
from semipilot.orchestrator import validate_plan

PLAN_ONE = {"feature": "x", "tasks": [{"id": "T1", "title": "the x module", "description": "Create src/a/x.py.",
                                       "depends_on": [], "expected_files": ["src/a/x.py", "tests/test_x.py"],
                                       "acceptance_checks": ["test_x"], "size": "S", "interfaces": []}]}


def add_change(hs, cid):
    src = hs.repo / "openspec" / "changes" / FEATURE
    dst = hs.repo / "openspec" / "changes" / cid
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("semipilot"))
    osm.find(hs.repo, cid).write_approval("Tester <t@t>", "low")


def write_goal(hs, changes, gid="g1", parallel=2, budget=None):
    d = hs.repo / ".semipilot" / "goals" / gid
    d.mkdir(parents=True, exist_ok=True)
    (d / "goal.md").write_text("# Goal\n\nBoth helpers, then a combined one.\n")
    data = {"goal": gid, "title": "helpers", "parallel": parallel, "changes": changes}
    if budget:
        data["budget"] = budget
    (d / "goal.yaml").write_text(json.dumps(data))  # JSON is YAML
    hs._git("add", "-A")
    hs._git("commit", "-q", "-m", "goal")
    return gm.load(hs.repo, gid)


@pytest.fixture
def three(tmp_path):
    hs = OpenSpecHarness(tmp_path, harness="copilot")
    for cid in ("calc-b", "calc-c"):
        add_change(hs, cid)
    hs._git("add", "-A")
    hs._git("commit", "-q", "-m", "more changes")
    hs.cfg["goals"]["worktree_dir"] = str(tmp_path / "worktrees")
    hs.cfg["goals"]["setup"] = []
    hs.scenario()
    return hs


CHANGES = [{"id": "calc", "touches": ["calc/add*", "tests/test_calc.py"]},
           {"id": "calc-b", "touches": ["calc/mul*", "tests/test_mul.py"]},
           {"id": "calc-c", "depends_on": ["calc", "calc-b"], "touches": ["calc/both.py"]}]


def test_overlap_rules():
    assert gm.globs_overlap(["src/**"], ["src/app/x.ts"])
    assert gm.globs_overlap(["supabase/migrations/**"], ["supabase/migrations/**"])
    assert not gm.globs_overlap(["src/app/**"], ["src/lib/**"])
    assert not gm.globs_overlap(["a.ts"], ["b.ts"])
    assert gm.globs_overlap(["src/app/page.tsx"], ["src/app/**"])


def test_check_and_approve(three):
    g = write_goal(three, CHANGES)
    errors, notes = gm.check(g)
    assert errors == [] and any("3 change(s), 2 can start right away" in n for n in notes)
    assert g.approval_problems()
    gm.approve(g)
    assert g.approval_problems() == []
    (three.repo / "openspec" / "changes" / "calc-b" / "design.md").write_text("# Design\n\nchanged\n")
    assert "edited after the approval" in g.approval_problems()[0]


def test_check_reports_every_problem(three):
    g = write_goal(three, [{"id": "calc", "touches": []},
                           {"id": "calc-b", "depends_on": ["calc-c"], "touches": ["x/**"]},
                           {"id": "calc-c", "depends_on": ["calc-b"], "touches": ["y/**"]},
                           {"id": "nope", "touches": ["z/**"]}])
    errors, _ = gm.check(g)
    text = "\n".join(errors)
    assert "calc: `touches:` is empty" in text
    assert "nope: no active change" in text
    assert "circle" in text


def test_overlapping_independent_changes_are_noted(three):
    g = write_goal(three, [{"id": "calc", "touches": ["calc/**"]}, {"id": "calc-b", "touches": ["calc/mul.py"]}])
    _, notes = gm.check(g)
    assert any("calc ↔ calc-b" in n for n in notes)


def test_plan_outside_the_goal_scope_is_rejected(three):
    errs = validate_plan(PLAN_ONE, three.cfg, scope=["src/b/**"])
    assert any("outside this change's share of the goal" in e for e in errs)
    assert not validate_plan(PLAN_ONE, three.cfg, scope=["src/a/**"])  # tests/ matches the test patterns


class FakeProc:
    """A child `semipilot run` that finishes after `ticks` polls, leaving a completed checkpoint."""
    live: list = []
    peak = 0

    def __init__(self, wt: Path, cid: str, verb: str, ticks: int = 2, reason="completed", usage=None):
        self.wt, self.cid, self.verb, self.ticks, self.reason, self.usage = wt, cid, verb, ticks, reason, usage
        self.pid = None
        FakeProc.live.append(cid)
        FakeProc.peak = max(FakeProc.peak, len(FakeProc.live))

    def poll(self):
        self.ticks -= 1
        if self.ticks > 0:
            return None
        branch = f"feat/{self.cid}"
        subprocess.run(["git", "checkout", "-q", "-B", branch], cwd=self.wt, capture_output=True)
        p = Layout(self.wt).progress(self.cid)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"stop_reason": self.reason, "branch": branch, "tasks": [],
                                 "budget": {"usage": {"total": self.usage or {}}}}))
        if self.cid in FakeProc.live:
            FakeProc.live.remove(self.cid)
        return 0


def make_spawn(log, **kw):
    def spawn(argv, cwd, env, log_path):
        verb, cid = argv[-2], argv[-1]
        log.append((verb, cid, json.loads(env["SEMIPILOT_GOAL"]), Path(cwd)))
        return FakeProc(Path(cwd), cid, verb, **kw)
    return spawn


def scheduler(hs, g, log, **kw):
    FakeProc.live, FakeProc.peak = [], 0
    return gm.Scheduler(hs.repo, hs.cfg, g, say=lambda m: None, spawn=make_spawn(log, **kw), sleep_fn=lambda s: None)


def test_goal_runs_independent_changes_side_by_side_then_the_dependent_one(three):
    g = write_goal(three, CHANGES)
    gm.approve(g)
    three._git("add", "-A")
    three._git("commit", "-q", "-m", "approve")
    log = []
    rc = three.do(lambda: scheduler(three, g, log).run())
    assert rc == 0
    order = [cid for _, cid, _, _ in log]
    assert set(order[:2]) == {"calc", "calc-b"} and order[2] == "calc-c"
    assert FakeProc.peak == 2                                   # the two independent ones at the same time
    env_c = log[2][2]
    assert env_c["scope"] == ["calc/both.py"] and env_c["base"] == "main"   # two deps: request targets the base
    wt_c = log[2][3]
    assert "feat/calc-b" in subprocess.run(["git", "branch", "--merged", "HEAD"], cwd=wt_c, capture_output=True,
                                           text=True).stdout   # the second dependency was merged in
    st = gm.load_state(three.cfg, three.repo, "g1")
    assert all(st.of(c["id"])["status"] == gm.DONE for c in g.changes)


def test_single_dependency_stacks_on_its_branch(three):
    g = write_goal(three, [{"id": "calc", "touches": ["calc/add.py"]},
                           {"id": "calc-b", "depends_on": ["calc"], "touches": ["calc/mul.py"]}])
    gm.approve(g)
    three._git("add", "-A")
    three._git("commit", "-q", "-m", "approve")
    log = []
    assert three.do(lambda: scheduler(three, g, log).run()) == 0
    assert log[1][2]["base"] == "feat/calc"


def test_overlapping_changes_never_run_together(three):
    g = write_goal(three, [{"id": "calc", "touches": ["calc/**"]}, {"id": "calc-b", "touches": ["calc/mul.py"]}],
                   parallel=3)
    gm.approve(g)
    three._git("add", "-A")
    three._git("commit", "-q", "-m", "approve")
    log = []
    assert three.do(lambda: scheduler(three, g, log).run()) == 0
    assert FakeProc.peak == 1 and len(log) == 2


def test_budget_used_up_starts_nothing_new(three):
    g = write_goal(three, [{"id": "calc", "touches": ["calc/add.py"]},
                           {"id": "calc-b", "depends_on": ["calc"], "touches": ["calc/mul.py"]}],
                   budget={"max_premium_requests": 10})
    gm.approve(g)
    three._git("add", "-A")
    three._git("commit", "-q", "-m", "approve")
    log = []
    rc = three.do(lambda: scheduler(three, g, log, usage={"premium_requests": 12}).run())
    assert [cid for _, cid, _, _ in log] == ["calc"] and log[0][2]["budget"]["max_premium_requests"] == 5.0
    assert rc == 3


def test_a_waiting_gate_lets_the_others_go_on(three):
    g = write_goal(three, [{"id": "calc", "touches": ["calc/add.py"]}, {"id": "calc-b", "touches": ["calc/mul.py"]}])
    gm.approve(g)
    three._git("add", "-A")
    three._git("commit", "-q", "-m", "approve")
    log = []

    def spawn(argv, cwd, env, log_path):
        cid = argv[-1]
        log.append(cid)
        return FakeProc(Path(cwd), cid, argv[-2], reason="plan_approval" if cid == "calc" else "completed")

    s = gm.Scheduler(three.repo, three.cfg, g, say=lambda m: None, spawn=spawn, sleep_fn=lambda s: None)
    assert three.do(s.run) == 3
    st = gm.load_state(three.cfg, three.repo, "g1")
    assert st.of("calc")["status"] == gm.WAITING and st.of("calc-b")["status"] == gm.DONE
    # `semipilot go` again with a person to ask: approve → the change continues with `approve`
    s2 = gm.Scheduler(three.repo, three.cfg, g, say=lambda m: None, spawn=spawn, sleep_fn=lambda s: None,
                      ask=lambda q: "y")
    three.do(s2.run)
    assert log[-1] == "calc"


def test_unapproved_goal_is_refused(three):
    g = write_goal(three, CHANGES)
    with pytest.raises(gm.GoalError, match="not approved"):
        three.do(lambda: scheduler(three, g, []).run())


# ---------------------------------------------------------------- the CLI: spec critique, goal, go
def cli(hs, *args):
    from semipilot.cli import main
    import yaml
    (hs.repo / ".semipilot" / "config.yaml").write_text(yaml.safe_dump(
        {k: v for k, v in hs.cfg.items() if not k.startswith("_")}))
    return hs.do(lambda: main(["--repo", str(hs.repo), *args]))


def test_spec_critique_runs_a_fresh_read_only_critic(three, capsys):
    from conftest import step
    three.scenario(extra={"Review the OpenSpec change": [step(stdout="### SPEC-CRITIC: APPROVED\nRisk tier: low\n")]})
    assert cli(three, "spec", "critique", "calc-b") == 0
    out = capsys.readouterr().out
    assert "SPEC-CRITIC: APPROVED" in out
    call = [c for c in three.calls() if "Gate 1 critic" in c["prompt"]][-1]
    assert "--allow-tool=write" not in call["argv"] and "--effort" in call["argv"]
    assert (three.repo / "openspec/changes/calc-b/semipilot/critique.md").exists()
    three.scenario(extra={"Review the OpenSpec change": [step(stdout="### SPEC-CRITIC: REJECTED\nRequired fix: x\n")]})
    assert cli(three, "spec", "critique", "calc-b") == 1


def test_goal_cli_check_approve_status(three, capsys):
    write_goal(three, CHANGES)
    assert cli(three, "goal", "check", "g1") == 0
    assert cli(three, "goal", "approve", "g1") == 0
    assert "approve g1" in three.git("log", "-1", "--format=%s")
    assert cli(three, "goal", "status", "g1") == 0
    out = capsys.readouterr().out
    assert "Goal g1: helpers — 0/3 change(s) done" in out


def test_go_without_anything_to_do(three, capsys):
    shutil.rmtree(three.repo / "openspec" / "changes" / "calc-b")
    shutil.rmtree(three.repo / "openspec" / "changes" / "calc-c")
    three._git("add", "-A")
    three._git("commit", "-q", "-m", "one change")
    assert cli(three, "status") == 0
    assert "semipilot go calc" in capsys.readouterr().out


def test_go_runs_a_goal_end_to_end_with_real_child_processes(three, capsys):
    """Two changes (they share calc/, so one after the other), each a real `semipilot run` in its own worktree."""
    shutil.rmtree(three.repo / "openspec" / "changes" / "calc-c")
    three._git("add", "-A")
    three._git("commit", "-q", "-m", "two changes")
    write_goal(three, [{"id": "calc", "touches": ["calc/**", "tests/**"]},
                       {"id": "calc-b", "touches": ["calc/**", "tests/**"]}])
    gm.approve(gm.load(three.repo, "g1"))
    three._git("add", "-A")
    three._git("commit", "-q", "-m", "approve")
    from semipilot.cli import main
    import yaml
    cfg = {k: v for k, v in three.cfg.items() if not k.startswith("_")}
    (three.repo / ".semipilot" / "config.yaml").write_text(yaml.safe_dump(cfg))
    three._git("add", "-A")
    three._git("commit", "-q", "-m", "config")
    rc = three.do(lambda: main(["--repo", str(three.repo), "goal", "run", "g1", "--poll", "0.3"]))
    out = capsys.readouterr().out
    assert rc == 0, out
    st = gm.load_state(three.cfg, three.repo, "g1")
    for cid in ("calc", "calc-b"):
        s = st.of(cid)
        assert s["status"] == gm.DONE, (cid, s, Path(s["log"]).read_text()[-3000:])
        p = gm.child_progress(s["worktree"], cid)
        assert p["goal"] == {"id": "g1", "scope": ["calc/**", "tests/**"], "base": "main"}
        assert p["base_branch"] == "main"
    assert "2/2 change(s) done" in out
