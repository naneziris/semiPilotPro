"""Interactive delivery (0.5): a change that says `Delivery: interactive` is built in a chat, proven with
`semipilot verify`, and accepted by `semipilot archive` — and `doctor` no longer fails on it."""
import json

import pytest

from semipilot import changes, metrics, openspec as osm
from semipilot.cli import change_attention, feature_state, main
from semipilot.config import Layout
from conftest import ADD_OK, CHANGE_PROPOSAL, FEATURE, MUL_OK, TEST_FILE_GOOD, TEST_FILE_MUL

QUIET = dict(log=lambda *_: None)


def set_proposal(hsc, risk_line="low — the tests would not catch overflow on very large integers.", delivery=None,
                 approve=True):
    text = CHANGE_PROPOSAL.replace("low — the tests would not catch overflow on very large integers.", risk_line)
    if delivery:
        text += f"\nDelivery: {delivery}\n"
    (hsc.change_dir / "proposal.md").write_text(text)
    if approve:
        tier, _ = hsc.change().risk()
        hsc.change().write_approval("Tester <t@t>", tier)
    hsc.git("add", "-A")
    hsc.git("commit", "-qm", "proposal")


def build_in_chat(hsc, extra=None, tick=True):
    """What /openspec-apply-change does on a work branch: tests named after the refs, the code, ticked boxes."""
    hsc.git("checkout", "-qb", "work/calc")
    files = {"calc/__init__.py": "", "calc/add.py": ADD_OK, "calc/mul.py": MUL_OK,
             "tests/test_calc.py": TEST_FILE_GOOD, "tests/test_mul.py": TEST_FILE_MUL, **(extra or {})}
    for rel, text in files.items():
        p = hsc.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    if tick:
        hsc.change().tick(["1.1", "1.2"])
    hsc.git("add", "-A")
    hsc.git("commit", "-qm", "build calc in a chat")


def verify(hsc, **kw):
    return hsc.do(lambda: changes.verify(hsc.repo, hsc.cfg, FEATURE, **QUIET, **kw))


# ---------------------------------------------------------------- the Delivery line and the risk cap
def test_delivery_line_is_parsed_and_kept_out_of_the_risk_note(hsc):
    assert hsc.change().delivery() == ("loop", "") and not hsc.change().interactive()
    set_proposal(hsc, delivery="interactive — a two-function helper")
    c = hsc.change()
    assert c.delivery() == ("interactive", "a two-function helper") and c.interactive()
    assert c.risk() == ("low", "the tests would not catch overflow on very large integers.")
    assert json.loads(c.approval_path.read_text())["delivery"] == "interactive"
    assert json.loads(c.approval_path.read_text())["delivery_reason"] == "a two-function helper"


def test_risk_cap_on_interactive_delivery(hsc):
    set_proposal(hsc, risk_line="high — the tests would not catch a slow path.", delivery="interactive", approve=False)
    assert any("not allowed for a high-risk change" in p for p in osm.static_problems(hsc.change()))
    set_proposal(hsc, risk_line="medium — the tests would not catch a slow path.", delivery="interactive", approve=False)
    assert any("needs a reason" in p for p in osm.static_problems(hsc.change()))
    set_proposal(hsc, risk_line="medium — the tests would not catch a slow path.", delivery="interactive — tiny",
                 approve=False)
    assert osm.static_problems(hsc.change()) == []
    set_proposal(hsc, delivery="chat", approve=False)
    assert any("'chat' is not one of loop, interactive" in p for p in osm.static_problems(hsc.change()))
    with pytest.raises(changes.ChangeError, match="not one of loop, interactive"):
        changes.approve(hsc.repo, hsc.cfg, FEATURE)


def test_a_risk_note_that_is_only_a_delivery_line_is_still_missing(hsc):
    set_proposal(hsc, risk_line="low", delivery="interactive", approve=False)
    assert any("not what the tests would not catch" in p for p in osm.static_problems(hsc.change()))


# ---------------------------------------------------------------- verify
def test_verify_writes_the_evidence(hsc):
    set_proposal(hsc, delivery="interactive")
    build_in_chat(hsc)
    v = verify(hsc)
    assert v["mode"] == "interactive" and not v["declared_after_build"]
    assert v["commit"] == hsc.git("rev-parse", "HEAD").strip() and v["branch"] == "work/calc"
    assert v["base_branch"] == "main" and v["base_commit"] == hsc.git("rev-parse", "main").strip()
    assert v["check_refs"] == {"test_add": ["tests/test_calc.py"], "test_mul": ["tests/test_mul.py"]}
    assert [r["name"] for r in v["checks"]] == ["build", "tests"] and all(r["passed"] for r in v["checks"])
    assert v["approval_hash"] == hsc.change().content_hash() and v["protect"] == "clean"
    assert "red before green" in " ".join(v["not_proven"])
    assert json.loads(hsc.change().verification_path.read_text())["commit"] == v["commit"]


def test_verify_refuses_a_loop_change_unless_declared_late(hsc):
    build_in_chat(hsc)
    with pytest.raises(changes.ChangeError, match="declares Delivery: loop"):
        verify(hsc)
    v = verify(hsc, declare=True)
    assert v["declared_after_build"] is True


def test_verify_late_on_medium_needs_a_reason(hsc):
    set_proposal(hsc, risk_line="medium — the tests would not catch a slow path.")
    build_in_chat(hsc)
    with pytest.raises(changes.ChangeError, match="needs --reason"):
        verify(hsc, declare=True)
    assert verify(hsc, declare=True, reason="two pure functions")["reason"] == "two pure functions"


def test_verify_refuses_when_sensitive_paths_raise_the_tier(hsc):
    hsc.cfg["autonomy"]["escalate"]["high"] = ["**/calc/**"]
    set_proposal(hsc, delivery="interactive")
    build_in_chat(hsc)
    with pytest.raises(changes.ChangeError, match=r"high risk \(raised by calc/"):
        verify(hsc)


def test_verify_escalated_to_medium_needs_a_reason(hsc):
    hsc.cfg["autonomy"]["escalate"]["medium"] = ["**/calc/**"]
    set_proposal(hsc, delivery="interactive")
    build_in_chat(hsc)
    with pytest.raises(changes.ChangeError, match="medium risk .*needs a reason"):
        verify(hsc)
    assert verify(hsc, reason="arithmetic only")["risk"]["effective"] == "medium"


def test_verify_refuses_missing_tests_dirty_trees_failing_checks_and_protected_changes(hsc):
    set_proposal(hsc, delivery="interactive")
    build_in_chat(hsc)
    (hsc.repo / "tests" / "test_mul.py").write_text("def test_other():\n    assert True\n")
    with pytest.raises(changes.ChangeError, match="commit your work first"):
        verify(hsc)
    hsc.git("commit", "-qam", "lose the mul test")
    with pytest.raises(changes.ChangeError, match="no test names the check ref\\(s\\) test_mul"):
        verify(hsc)
    (hsc.repo / "tests" / "test_mul.py").write_text(TEST_FILE_MUL.replace("== 6", "== 7"))
    hsc.git("commit", "-qam", "a failing test")
    with pytest.raises(changes.ChangeError, match="a check failed"):
        verify(hsc)
    (hsc.repo / "tests" / "test_mul.py").write_text(TEST_FILE_MUL)
    (hsc.repo / ".env").write_text("TOKEN=x\n")
    hsc.git("add", "-A")
    hsc.git("add", "-f", ".env")
    hsc.git("commit", "-qm", "the test back, and an env file")
    with pytest.raises(changes.ChangeError, match="protect"):
        verify(hsc)
    assert not hsc.change().verification_path.exists()


def test_verify_refuses_an_edit_after_approval_and_an_empty_diff(hsc):
    set_proposal(hsc, delivery="interactive")
    with pytest.raises(changes.ChangeError, match="nothing to verify"):
        verify(hsc)
    build_in_chat(hsc)
    (hsc.change_dir / "design.md").write_text("# Design\n\nchanged in the chat\n")
    hsc.git("commit", "-qam", "edit the approved change")
    with pytest.raises(changes.ChangeError, match="changed after approval"):
        verify(hsc)


def test_verify_refuses_a_change_built_by_the_loop(hsc):
    hsc.scenario()
    hsc.run()
    with pytest.raises(changes.ChangeError, match="built by `semipilot run`"):
        verify(hsc, declare=True)


# ---------------------------------------------------------------- archive
def test_archive_accepts_a_verified_interactive_change_after_the_merge(hsc):
    set_proposal(hsc, delivery="interactive")
    build_in_chat(hsc)
    verify(hsc)
    hsc.git("add", "-A")
    hsc.git("commit", "-qm", "verification")
    with pytest.raises(changes.ChangeError, match="you are on the work branch"):
        changes.archive(hsc.repo, hsc.cfg, FEATURE, **QUIET)
    hsc.git("checkout", "-q", "main")
    with pytest.raises(changes.ChangeError, match="no semipilot run and no verification.*semipilot verify calc"):
        changes.archive(hsc.repo, hsc.cfg, FEATURE, **QUIET)
    hsc.git("merge", "-q", "--no-ff", "-m", "merge", "work/calc")
    moved = hsc.do(lambda: changes.archive(hsc.repo, hsc.cfg, FEATURE, **QUIET))
    assert (moved / "semipilot" / "verification.json").exists()
    rows = metrics.collect(hsc.repo)
    assert [(r["feature"], r["status"], r["first_pass"]) for r in rows] == [("calc", "interactive", None)]
    assert "1 change(s) built interactively (100% of delivered)" in metrics.summary(rows)
    assert "| calc |" in metrics.table(rows)


def test_archive_refuses_a_verification_that_no_longer_holds(hsc):
    set_proposal(hsc, delivery="interactive")
    build_in_chat(hsc)
    verify(hsc)
    hsc.git("add", "-A")
    hsc.git("commit", "-qm", "verification")
    hsc.git("checkout", "-q", "main")
    hsc.git("merge", "-q", "--no-ff", "-m", "merge", "work/calc")
    (hsc.change_dir / "design.md").write_text("# Design\n\nedited after verify\n")
    hsc.change().write_approval("Tester <t@t>", "low")  # even re-approved: the verification was for other files
    hsc.git("commit", "-qam", "edit")
    with pytest.raises(changes.ChangeError, match="edited after `semipilot verify`"):
        changes.archive(hsc.repo, hsc.cfg, FEATURE, **QUIET)


def test_archive_warns_about_code_changed_after_verification(hsc):
    set_proposal(hsc, delivery="interactive")
    build_in_chat(hsc)
    verify(hsc)
    hsc.git("add", "-A")
    hsc.git("commit", "-qm", "verification")
    (hsc.repo / "calc" / "mul.py").write_text(MUL_OK + "\n# tweak\n")
    hsc.git("commit", "-qam", "a tweak after verify")
    hsc.git("checkout", "-q", "main")
    hsc.git("merge", "-q", "--no-ff", "-m", "merge", "work/calc")
    said = []
    hsc.do(lambda: changes.archive(hsc.repo, hsc.cfg, FEATURE, log=said.append))
    assert any("changed after verification: calc/mul.py" in s for s in said)


# ---------------------------------------------------------------- status and doctor
def test_status_states_for_interactive_changes(hsc):
    lay = Layout(hsc.repo)
    build_in_chat(hsc)
    assert feature_state(lay, FEATURE, hsc.cfg)[0] == "tasks ticked without a run or a verification"
    assert change_attention(lay, FEATURE) == "tasks ticked without a run or a verification"
    hsc.git("checkout", "-q", "main")
    set_proposal(hsc, delivery="interactive")
    assert feature_state(lay, FEATURE, hsc.cfg)[0] == "approved for interactive delivery"
    hsc.git("branch", "-qD", "work/calc")
    build_in_chat(hsc)
    assert feature_state(lay, FEATURE, hsc.cfg)[0] == "approved for interactive delivery, tasks ticked"
    assert change_attention(lay, FEATURE) is None  # declared: not a surprise
    verify(hsc)
    assert feature_state(lay, FEATURE, hsc.cfg) == ("built interactively, verified",
                                                    f"merge, then `semipilot archive {FEATURE}` on the base branch")


def test_doctor_does_not_fail_on_change_state(hsc, capsys, monkeypatch):
    monkeypatch.chdir(hsc.repo)
    build_in_chat(hsc)  # ticked, undeclared, no run: the old doctor printed a failing [!!] line for this
    main(["doctor"])
    out = capsys.readouterr().out
    assert "[!!] change" not in out
    assert "1 change(s) need attention (calc) → `semipilot status`" in out


def test_verify_cli(hsc, capsys, monkeypatch):
    set_proposal(hsc, delivery="interactive")
    build_in_chat(hsc)
    monkeypatch.chdir(hsc.repo)
    monkeypatch.setattr("semipilot.cli.load_config", lambda repo: hsc.cfg)
    assert main(["verify", FEATURE]) == 0
    out = capsys.readouterr().out
    assert "verified calc at" in out and "2 check ref(s) with tests" in out and "not proven" in out
    assert main(["verify", FEATURE, "--base", "HEAD"]) == 1
    assert "Not verified: nothing to verify" in capsys.readouterr().out
