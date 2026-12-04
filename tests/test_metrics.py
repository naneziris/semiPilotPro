"""`semipilot metrics`: one line per feature, built from the checkpoints (metrics.py)."""
import json

from semipilot import cli, metrics
from conftest import ADD_BAD, ADD_OK, step, write


def run_cli(h, *args):
    return h.do(lambda: cli.main(["--repo", str(h.repo), *args]))


def test_a_clean_run_is_a_first_pass(hc, monkeypatch, capsys):
    hc.scenario()
    _, reason = hc.run()
    assert reason == "completed"
    [row] = metrics.collect(hc.repo)
    assert row["feature"] == "calc" and row["first_pass"] is True and row["rework"] == 0 and row["drift"] == "none"
    assert row["tasks"] == "2/2" and row["rejections"] == {"critics": 0, "human": 0, "blocked": 0}
    assert row["plan_to_mr_hours"] is None                                       # no merge request yet
    monkeypatch.setattr(cli, "load_config", lambda repo, path=None: hc.cfg)
    assert run_cli(hc, "metrics") == 0
    out = capsys.readouterr().out
    assert "1 finished run(s): 1 first pass (100%)" in out and "| calc |" in out


def test_retries_and_rejections_are_rework(hc):
    reject = {"exit": 0, "stdout": json.dumps({"verdict": "reject", "issues": ["too big"]})}
    accept = {"exit": 0, "stdout": json.dumps({"verdict": "accept", "issues": []})}
    hc.scenario(critics=[reject, accept],
                implementer_t1=[step(actions=[write("calc/__init__.py", ""), write("calc/add.py", ADD_BAD)]),
                                step(actions=[write("calc/__init__.py", ""), write("calc/add.py", ADD_OK)])])
    _, reason = hc.run()
    assert reason == "completed"
    [row] = metrics.collect(hc.repo)
    assert row["first_pass"] is False and row["rework"] == 1 and row["rejections"]["critics"] == 1


def test_drift_from_scope_warnings():
    assert metrics.drift([]) == "none"
    assert metrics.drift(["T1: touched 1 file(s) outside scope (within tolerance): x.py"]) == "minor"
    assert metrics.drift(["T1: scope violation: 4 files outside expected_files"]) == "major"


def test_plan_to_mr_hours_and_human_replans():
    row = metrics.feature_row({"feature": "f", "stop_reason": "completed", "tasks": [{"status": "done", "attempts": 1}],
                               "plan_accepted_at": "2026-11-01T10:00:00+00:00", "replans": 2,
                               "plan_approval": {"at": "2026-11-01T12:00:00+00:00"},
                               "mr": {"at": "2026-11-01T15:30:00+00:00", "url": "u"}, "final_checks_passed": True})
    assert row["plan_to_mr_hours"] == 3.5 and row["rework"] == 2 and row["first_pass"] is False
    assert row["rejections"]["human"] == 2 and row["date"] == "2026-11-01"


def test_write_regenerates_the_file(hc, monkeypatch, capsys):
    hc.scenario()
    hc.run()
    capsys.readouterr()
    monkeypatch.setattr(cli, "load_config", lambda repo, path=None: hc.cfg)
    assert run_cli(hc, "metrics", "--write") == 0
    text = (hc.repo / ".semipilot" / "metrics.md").read_text()
    assert text.startswith("# Metrics") and "regenerate instead of editing" in text and "| calc |" in text
    capsys.readouterr()
    assert run_cli(hc, "metrics", "--json") == 0
    assert json.loads(capsys.readouterr().out)[0]["feature"] == "calc"
