"""semiPilot as an add-on to OpenSpec (0.5): the adapter, the approval gate, the loop on a change folder, tasks.md
ticking, rollback, archive, migrate and evals from archived changes."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from semipilot import changes, evals, openspec as osm
from semipilot import orchestrator as orch
from semipilot.cli import main
from conftest import (CHANGE_SPEC, CHANGE_TASKS, FAKE_OPENSPEC, FEATURE, PLAN_OS, SPEC, OpenSpecHarness, step,
                      task_of, write)


# ---------------------------------------------------------------- adapter
def test_adapter_reads_the_change(hsc):
    c = hsc.change()
    sc = c.scenarios()
    assert [(s.spec, s.requirement, s.name, s.ref) for s in sc] == [
        ("calc", "Addition", "Sum of two numbers", "test_add"), ("calc", "Multiplication", "Product of two numbers", "test_mul")]
    assert c.risk() == ("low", "the tests would not catch overflow on very large integers.")
    assert c.tags() == ["calc"] and c.title() == "Calc" and c.kind() == "feat"
    assert [(i.id, i.done) for i in c.task_items()] == [("1.1", False), ("1.2", False)]
    text = c.requirements_text()
    assert "status: approved" in text and "risk: low" in text and "# Requirement: Calc" in text
    crit, untagged = orch.parse_acceptance_criteria(text, osm.DEFAULT_TAG_REGEX)
    assert [x["ref"] for x in crit] == ["test_add", "test_mul"] and not untagged
    assert c.spec_changes() == [("ADDED", "calc", "Addition"), ("ADDED", "calc", "Multiplication")]


def test_tags_override_and_add(hsc):
    p = hsc.change_dir / "proposal.md"
    p.write_text(p.read_text() + "\nTags: billing, orders\n")
    assert hsc.change().tags() == ["billing", "orders"]
    p.write_text(p.read_text().replace("Tags: billing, orders", "Tags: + billing"))
    assert hsc.change().tags() == ["calc", "billing"]


def test_hash_ignores_ticks_but_catches_edits(hsc):
    c = hsc.change()
    assert c.approval_problems() == []
    c.tick(["1.1"])
    assert c.approval_problems() == []  # progress is not an edit
    (hsc.change_dir / "specs" / "calc" / "spec.md").write_text(CHANGE_SPEC.replace("returns 5", "returns 6"))
    probs = c.approval_problems()
    assert probs and "specs/calc/spec.md" in probs[0] and "new approval" in probs[0]


def test_set_done_ticks_exactly(hsc):
    c = hsc.change()
    assert c.tick(["1.2"])
    assert [i.done for i in c.task_items()] == [False, True]
    assert c.set_done({"1.1"})
    assert [i.done for i in c.task_items()] == [True, False]
    assert not c.set_done({"1.1"})


def test_static_problems_find_untagged_dup_and_risk(hsc):
    spec = hsc.change_dir / "specs" / "calc" / "spec.md"
    spec.write_text(CHANGE_SPEC.replace(" [check: test_mul]", " [check: test_add]"))
    p = hsc.change_dir / "proposal.md"
    p.write_text(p.read_text().split("## Risk")[0])
    probs = osm.static_problems(hsc.change())
    assert any("more than one scenario: test_add" in x for x in probs)
    assert any("## Risk" in x for x in probs)
    spec.write_text(CHANGE_SPEC.replace(" [check: test_mul]", ""))
    assert any("untagged scenario: calc › Multiplication" in x for x in osm.static_problems(hsc.change()))


# ---------------------------------------------------------------- approval
def test_spec_approve_writes_a_hash_pinned_approval(hsc):
    (hsc.change_dir / "semipilot" / "approval.json").unlink()
    path, notes = changes.approve(hsc.repo, hsc.cfg, FEATURE, by="Ann <a@x>")
    a = json.loads(path.read_text())
    assert a["approved_by"] == "Ann <a@x>" and a["risk"] == "low" and a["hash"] == hsc.change().content_hash()
    assert set(a["files"]) == {"proposal.md", "design.md", "tasks.md", "specs/calc/spec.md"}
    assert ["validate", FEATURE, "--type", "change"] in [json.loads(l) for l in hsc.os_calls.read_text().splitlines()]


def test_spec_approve_refuses_unprovable_or_invalid_changes(hsc):
    (hsc.change_dir / "specs" / "calc" / "spec.md").write_text(CHANGE_SPEC.replace(" [check: test_mul]", ""))
    with pytest.raises(changes.ChangeError, match="untagged scenario"):
        changes.approve(hsc.repo, hsc.cfg, FEATURE)
    (hsc.change_dir / "specs" / "calc" / "spec.md").write_text(CHANGE_SPEC)
    with pytest.raises(changes.ChangeError, match="only an APPROVED"):
        changes.approve(hsc.repo, hsc.cfg, FEATURE, verdict="REJECTED")
    os.environ["FAKE_OPENSPEC_INVALID"] = "1"
    try:
        with pytest.raises(changes.ChangeError, match="openspec validate"):
            changes.approve(hsc.repo, hsc.cfg, FEATURE)
    finally:
        os.environ.pop("FAKE_OPENSPEC_INVALID")


# ---------------------------------------------------------------- preflight
def _preflight_error(hs):
    with pytest.raises(orch.PreflightError) as e:
        hs.run(preflight_only=True)
    return str(e.value)


def test_preflight_refuses_an_unapproved_change(hsc):
    (hsc.change_dir / "semipilot" / "approval.json").unlink()
    hsc.git("commit", "-qam", "drop approval")
    hsc.scenario()
    msg = _preflight_error(hsc)
    assert "not approved" in msg and f"/semipilot-spec-critic {FEATURE}" in msg


def test_preflight_refuses_a_change_edited_after_approval(hsc):
    (hsc.change_dir / "design.md").write_text("# Design\n\nsomething else\n")
    hsc.git("commit", "-qam", "quiet edit")
    hsc.scenario()
    msg = _preflight_error(hsc)
    assert "changed after approval: design.md" in msg
    assert not hsc.calls()  # refused before any spend


def test_preflight_refuses_untagged_scenarios_and_plain_changes(hsc):
    hsc.scenario()
    (hsc.change_dir / "specs" / "calc" / "spec.md").write_text(CHANGE_SPEC.replace(" [check: test_mul]", ""))
    hsc.change().write_approval("t", "low")  # even an approved one: the tag is a contract
    hsc.git("add", "-A"); hsc.git("commit", "-qm", "untag")
    assert "without a machine-checkable [check: ...] tag" in _preflight_error(hsc)
    (hsc.change_dir / ".openspec.yaml").write_text("schema: spec-driven\n")
    (hsc.repo / "openspec" / "config.yaml").write_text("schema: spec-driven\n")
    hsc.git("commit", "-qam", "plain")
    assert "plain OpenSpec change" in _preflight_error(hsc)


def test_preflight_runs_openspec_validate(hsc):
    hsc.scenario()
    os.environ["FAKE_OPENSPEC_INVALID"] = "1"
    try:
        assert "`openspec validate calc` failed" in _preflight_error(hsc)
    finally:
        os.environ.pop("FAKE_OPENSPEC_INVALID")
    cfg = json.loads(json.dumps(hsc.cfg))
    cfg["openspec"]["command"] = "definitely-not-openspec-xyz"
    with pytest.raises(orch.PreflightError, match="is not installed"):
        hsc.run(cfg=cfg, preflight_only=True)
    cfg["openspec"]["validate"] = False
    o, r = hsc.run(cfg=cfg, preflight_only=True)
    assert r == "preflight_ok"


# ---------------------------------------------------------------- the loop on a change
def test_happy_path_on_a_change_ticks_tasks_in_the_task_commits(hs):
    hs.scenario()
    o, reason = hs.run()
    assert reason == "completed"
    p = hs.progress()
    assert p["openspec"]["initial_done"] == [] and p["openspec"]["change"] == "openspec/changes/calc"
    t1, t2 = (hs.task(t)["commit"] for t in ("T1", "T2"))
    assert hs.ticks(t1) == ["1.1"] and hs.ticks(t2) == ["1.1", "1.2"]
    assert "openspec/changes/calc/tasks.md" in hs.git("show", "--name-only", "--format=", t1)
    assert hs.task("T1")["diff"]["files"] == 2  # the tick is bookkeeping, not counted as code
    # every semipilot artifact sits in the change folder, so it is archived with it
    for f in ("open-questions.md", "decisions.md", "report.md", "implementation-plan.md", "implementation-progress.json", "plan.json"):
        assert (hs.feat / f).exists(), f
    assert not (hs.repo / ".semipilot" / "features").exists()
    assert hs.change().approval_problems() == []  # ticking did not invalidate the approval
    rep = hs.report()
    assert "### Evidence per scenario" in rep and "calc › Addition › Sum of two numbers" in rep
    assert "openspec/changes/calc/tasks.md" not in rep.split("### Where the change is")[1].split("###")[0]
    assert "OpenSpec change: `openspec/changes/calc/`" in rep
    plan_md = (hs.feat / "implementation-plan.md").read_text()
    assert "Covers tasks.md: 1.1" in plan_md
    plan_prompt = next(c["prompt"] for c in hs.calls() if "Output **only** a JSON object matching" in c["prompt"])
    assert "`1.1`: 1.1 Add the add function" in plan_prompt and "covers" in plan_prompt
    impl = next(c["prompt"] for c in hs.calls() if "Implement **only task T1**" in c["prompt"])
    assert "openspec/changes/calc/" in impl and "Never create, change or delete anything under `openspec/`" in impl
    assert hs.git("rev-parse", "--abbrev-ref", "HEAD").strip() == "feat/calc"


def test_plan_must_cover_every_open_task_item(hsc):
    bad = json.loads(json.dumps(PLAN_OS))
    del bad["tasks"][1]["covers"]
    hsc.scenario(planner=[step(stdout=json.dumps(bad)), step(stdout=json.dumps(PLAN_OS))])
    o, reason = hsc.run()
    assert reason == "completed"
    second = [c["prompt"] for c in hsc.calls() if "Output **only** a JSON object matching" in c["prompt"]][1]
    assert "tasks.md item 1.2 is not covered by any task" in second


def test_validate_plan_openspec_rules():
    cfg = {"guardrails": {"max_expected_files_per_task": 5}}
    items = [osm.TaskItem("1.1", "a", False, 0), osm.TaskItem("1.2", "b", True, 1)]
    plan = json.loads(json.dumps(PLAN_OS))
    plan["tasks"][1]["covers"] = ["9.9"]
    plan["tasks"][0]["expected_files"].append("openspec/changes/calc/tasks.md")
    errs = orch.validate_plan(plan, cfg, items=items, forbidden=["openspec/"])
    assert any("covers '9.9'" in e for e in errs)
    assert any("openspec/changes/calc/tasks.md" in e and "never edits them" in e for e in errs)
    assert not any("1.2 is not covered" in e for e in errs)  # already done before the run


def test_an_implementer_editing_the_change_is_a_scope_violation(hsc):
    tamper = [write("calc/__init__.py", ""), write("calc/add.py", "def add(a, b):\n    return a + b\n"),
              {"append": "openspec/changes/calc/specs/calc/spec.md", "content": "\n(relaxed)\n"}]
    good = [write("calc/__init__.py", ""), write("calc/add.py", "def add(a, b):\n    return a + b\n")]
    hsc.scenario(implementer_t1=[step(actions=tamper), step(actions=good)])
    o, reason = hsc.run()
    assert reason == "completed"
    assert any("changed the OpenSpec change or specs" in w for w in hsc.progress()["warnings"])
    assert "(relaxed)" not in (hsc.change_dir / "specs" / "calc" / "spec.md").read_text()
    assert hsc.change().approval_problems() == []


def test_rollback_unticks_what_it_reverts(hsc):
    hsc.scenario()
    hsc.run()
    o = hsc.loop()
    hsc.do(lambda: o.rollback("T2"))
    assert hsc.ticks() == ["1.1"]
    o = hsc.loop()
    hsc.do(lambda: o.rollback("T1"))
    assert hsc.ticks() == []
    assert hsc.git("status", "--porcelain").strip() == ""


def test_rollback_of_an_independent_task_survives_neighbouring_ticks(hsc):
    plan = json.loads(json.dumps(PLAN_OS))
    plan["tasks"][1]["depends_on"] = []  # T1 and T2 independent: reverting T1 alone touches the line next to T2's tick
    hsc.scenario(planner=[step(stdout=json.dumps(plan))])
    hsc.run()
    o = hsc.loop()
    hsc.do(lambda: o.rollback("T1"))
    assert hsc.ticks() == ["1.2"]
    assert hsc.task("T1")["status"] == "pending" and hsc.task("T2")["status"] == "done"


def test_items_ticked_before_the_run_stay_ticked(hsc):
    c = hsc.change()
    c.tick(["1.1"])
    hsc.git("commit", "-qam", "1.1 done by hand")
    plan = json.loads(json.dumps(PLAN_OS))
    plan["tasks"][0]["covers"] = []
    hsc.scenario(planner=[step(stdout=json.dumps(plan))])
    o, reason = hsc.run()
    assert reason == "completed"
    assert hsc.progress()["openspec"]["initial_done"] == ["1.1"]
    o = hsc.loop()
    hsc.do(lambda: o.rollback("T1"))
    assert hsc.ticks() == ["1.1"]


def test_mr_body_has_spec_changes_and_scenario_evidence(hsc):
    from semipilot import review
    hsc.scenario()
    o, _ = hsc.run()
    body = review.mr_body(o, "#12")
    assert "### Spec changes" in body and "- added: `calc` — Addition" in body
    assert body.index("### Spec changes") < body.index("### For the reviewer") < body.index("### Verification")
    assert "calc › Multiplication › Product of two numbers — `test_mul` (T2" in body


# ---------------------------------------------------------------- status, doctor, metrics
def test_status_shows_change_stages(hsc, capsys):
    from semipilot.cli import feature_state
    from semipilot.config import Layout
    lay = Layout(hsc.repo)
    assert feature_state(lay, FEATURE, hsc.cfg)[0] == "change approved"
    (hsc.change_dir / "design.md").write_text("# Design\n\nedited\n")
    assert feature_state(lay, FEATURE, hsc.cfg)[0] == "changed after approval"
    (hsc.change_dir / "semipilot" / "approval.json").unlink()
    assert feature_state(lay, FEATURE, hsc.cfg)[0] == "change drafted, not approved"
    (hsc.change_dir / ".openspec.yaml").write_text("schema: spec-driven\n")
    (hsc.repo / "openspec" / "config.yaml").write_text("schema: spec-driven\n")
    assert feature_state(lay, FEATURE, hsc.cfg)[0].startswith("plain OpenSpec change")


# ---------------------------------------------------------------- archive
def test_archive_refuses_without_a_completed_run(hsc):
    with pytest.raises(changes.ChangeError, match="no semipilot run and no verification on this branch"):
        changes.archive(hsc.repo, hsc.cfg, FEATURE)


def test_archive_after_merge(hsc):
    hsc.scenario()
    hsc.run()
    with pytest.raises(changes.ChangeError, match="you are on the run branch"):
        changes.archive(hsc.repo, hsc.cfg, FEATURE)
    hsc.git("checkout", "-q", "main")
    hsc.git("merge", "-q", "--no-ff", "-m", "merge", "feat/calc")
    moved = hsc.do(lambda: changes.archive(hsc.repo, hsc.cfg, FEATURE, log=lambda *_: None))
    assert moved.name.endswith("-calc") and (moved / "semipilot" / "report.md").exists()
    assert "[check: test_add]" in (hsc.repo / "openspec" / "specs" / "calc" / "spec.md").read_text()
    from semipilot import metrics
    rows = metrics.collect(hsc.repo)
    assert [r["feature"] for r in rows] == ["calc"] and rows[0]["status"] == "completed"


def test_archive_plain_skips_the_checks(hsc):
    moved = hsc.do(lambda: changes.archive(hsc.repo, hsc.cfg, FEATURE, plain=True, log=lambda *_: None))
    assert moved.parent.name == "archive"


# ---------------------------------------------------------------- migrate
def test_migrate_a_v7_feature(tmp_path):
    from conftest import Harness
    h = Harness(tmp_path)
    (h.repo / "openspec").mkdir()
    (h.repo / "openspec" / "config.yaml").write_text("schema: semipilot\n")
    (h.feat / "requirements.md").write_text(SPEC.replace("status: approved\n", "status: approved\nrisk: medium\n")
                                            + "\n## Knowledge References\n- Tags: calc\n")
    dest = changes.migrate(h.repo, h.cfg, FEATURE)
    c = osm.find(h.repo, FEATURE)
    assert c.uses_semipilot() and c.risk()[0] == "medium" and c.tags() == ["calc"]
    assert [s.ref for s in c.scenarios()] == ["test_add", "test_mul"]
    assert [i.id for i in c.task_items()] == ["1.1", "1.2"]
    assert c.approval() is None  # a migrated change is a draft: approved again by a human
    with pytest.raises(changes.ChangeError, match="exists already"):
        changes.migrate(h.repo, h.cfg, FEATURE)


# ---------------------------------------------------------------- evals from changes
def test_eval_from_change_with_the_gate(hsc):
    hsc.scenario()
    hsc.run()
    hsc.git("checkout", "-q", "main")
    hsc.git("merge", "-q", "--no-ff", "-m", "merge", "feat/calc")
    hidden = "from calc.add import add\n\ndef test_hidden_add():\n    assert add(20, 22) == 42\n"
    cmd = f"{sys.executable} -B -m pytest -q -p no:cacheprovider tests/test_hidden_add.py"

    def writer(repo, cfg, change, base, merged, locked, log=print):
        assert "tests/test_calc.py" in locked
        return {"files": {"tests/test_hidden_add.py": hidden}, "command": cmd, "model": "other-model"}

    r = evals.from_change(hsc.repo, hsc.cfg, FEATURE, writer=writer, log=lambda *_: None)
    assert r["status"] == "ready"
    d = r["dir"]
    assert (d / "hidden" / "tests" / "test_hidden_add.py").exists()
    t = evals.load_yaml(d / "task.yaml")
    assert t["accept"] == [cmd] and t["source"]["ref"] == hsc.progress()["base_commit"]
    assert (d / "change" / "semipilot" / "approval.json").exists() and not (d / "change" / "semipilot" / "report.md").exists()
    assert [x["problems"] for x in evals.tasks(hsc.repo)] == [[]]

    def lazy(repo, cfg, change, base, merged, locked, log=print):  # passes on the base too: proves nothing
        return {"files": {"tests/test_hidden_add.py": "def test_hidden_add():\n    assert True\n"}, "command": cmd}

    r = evals.from_change(hsc.repo, hsc.cfg, FEATURE, writer=lazy, force=True, log=lambda *_: None)
    assert r["status"] == "draft" and "passes on the base commit too" in r["reason"]
    assert any("draft:" in p for p in evals.tasks(hsc.repo)[0]["problems"])


def test_eval_trial_installs_the_change(hsc, tmp_path):
    hsc.scenario()
    hsc.run()
    hsc.git("checkout", "-q", "main")
    hsc.git("merge", "-q", "--no-ff", "-m", "merge", "feat/calc")
    r = evals.from_change(hsc.repo, hsc.cfg, FEATURE, hidden=False, log=lambda *_: None)
    task = next(t for t in evals.tasks(hsc.repo) if t["name"] == FEATURE)
    code = evals.prepare(task, {"name": "base", "dir": None, "config": {}}, {}, tmp_path / "trial", tmp_path / "st")
    c = osm.find(code, FEATURE)
    assert c and not c.archived and c.approval_problems() == [] and not any(i.done for i in c.task_items())
    assert evals.progress_file(code, task).parent == c.sp_dir


def test_eval_results_record_variant_setup_and_normalise_cost(tmp_path):
    assert evals.normalized_cost({"premium_requests": 10}, 0.04) == 0.4
    assert evals.normalized_cost({"cost_usd": 1.5, "premium_requests": 10}, 0.04) == 1.5
    s = evals.variant_setup({"harness": "copilot"}, {"config": {"harness": "claude", "models": {"implementer": "m1"}}})
    assert s == {"harness": "claude", "models": {"implementer": "m1"}}


# ---------------------------------------------------------------- init
def test_init_installs_the_schema(tmp_path, capsys):
    repo = tmp_path / "p"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    (repo / "pyproject.toml").write_text("[project]\nname='x'\n")
    (repo / "openspec").mkdir()
    (repo / "openspec" / "config.yaml").write_text("schema: spec-driven\n\n# rules: ...\n")
    assert main(["--repo", str(repo), "init"]) == 0
    out = capsys.readouterr().out
    assert (repo / "openspec" / "schemas" / "semipilot" / "schema.yaml").exists()
    cfg = (repo / "openspec" / "config.yaml").read_text()
    assert cfg.startswith("schema: semipilot") and "# rules: ..." in cfg
    assert "/openspec-propose" in out and not (repo / ".semipilot" / "features").exists()
    (repo / "openspec" / "config.yaml").write_text("schema: spec-driven\n")
    assert main(["--repo", str(repo), "init", "--per-change"]) == 0
    assert (repo / "openspec" / "config.yaml").read_text() == "schema: spec-driven\n"


# ---------------------------------------------------------------- the real OpenSpec CLI (optional)
REAL = shutil.which("openspec") or os.environ.get("SEMIPILOT_OPENSPEC_CLI")


@pytest.mark.skipif(not REAL, reason="the OpenSpec CLI is not installed")
def test_real_openspec_keeps_semipilot_files_and_tags(hsc):
    """Phase-0 assumptions, against the real CLI: validate accepts the tagged change and the schema's approval
    artifact; archive keeps semipilot/ and the check tags reach openspec/specs/."""
    cfg = json.loads(json.dumps(hsc.cfg))
    cfg["openspec"]["command"] = REAL
    ok, out = osm.validate(cfg, hsc.repo, FEATURE)
    assert ok, out
    r = osm.run_cli(cfg, hsc.repo, "instructions", "apply", "--change", FEATURE, "--json")
    assert json.loads(r.stdout)["state"] == "ready"
    (hsc.change_dir / "semipilot" / "approval.json").unlink()
    r = osm.run_cli(cfg, hsc.repo, "instructions", "apply", "--change", FEATURE, "--json")
    assert json.loads(r.stdout)["state"] == "blocked"  # apply requires the approval artifact
    hsc.change().write_approval("t", "low")
    ok, out = osm.archive(cfg, hsc.repo, FEATURE)
    assert ok, out
    moved = osm.archived_dir(hsc.repo, FEATURE)
    assert (moved / "semipilot" / "approval.json").exists()
    assert "[check: test_mul]" in (hsc.repo / "openspec" / "specs" / "calc" / "spec.md").read_text()


def test_resume_refuses_a_change_edited_during_the_run(hsc):
    hsc.scenario()
    # medium risk: the run stops at the plan, and the change is edited while it waits
    p = hsc.change_dir / "proposal.md"
    p.write_text(p.read_text().replace("low — the tests", "medium — the tests"))
    hsc.change().write_approval("t", "medium")
    hsc.git("add", "-A"); hsc.git("commit", "-qm", "medium")
    o, reason = hsc.run()
    assert reason == "plan_approval"
    (hsc.change_dir / "design.md").write_text("# Design\n\nchanged mid-run\n")
    hsc.git("commit", "-qam", "edit during the run")
    with pytest.raises(orch.PreflightError, match="changed after approval: design.md"):
        hsc.resume()
    hsc.git("checkout", "-q", "main")  # from another branch the run branch's files are checked
    with pytest.raises(orch.PreflightError, match="on feat/calc: changed after approval"):
        hsc.resume()
    hsc.git("checkout", "-q", "feat/calc")
    hsc.change().write_approval("t", "medium")
    hsc.git("add", "-A"); hsc.git("commit", "-qm", "re-approved")
    o = hsc.loop()
    hsc.do(lambda: o.approve_plan())
    o, reason = hsc.resume()
    assert reason == "completed"
