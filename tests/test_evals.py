"""`semipilot eval`: past tasks run through the whole loop in fresh copies, judged by acceptance commands the agents
never see (evals.py). The trials here run the real `semipilot run` as a subprocess against the fake agent."""
import json
import sys
from pathlib import Path

import pytest

from semipilot import cli, evals
from conftest import ADD_BAD, FAKE, step, write, write_change

HIDDEN_TEST = "from calc.add import add\nfrom calc.mul import mul\n\ndef test_hidden():\n    assert add(2, 2) == 4 and mul(3, 3) == 9\n"


def make_suite(hc, runs=2):
    """A project with one eval task: build calc from an empty package; a hidden test decides."""
    root = hc.repo / "harness-evals"
    task = root / "calc"
    (task / "repo").mkdir(parents=True)
    (task / "repo" / "README.md").write_text("calc\n")
    (task / "hidden").mkdir()
    (task / "hidden" / "hidden_test.py").write_text(HIDDEN_TEST)
    write_change(task / "change")
    (task / "task.yaml").write_text(
        "description: two pure functions\nsource: repo\n"
        f"accept:\n  - \"{sys.executable} -B -m pytest -q -p no:cacheprovider hidden_test.py\"\n"
        "timeout_minutes: 5\n")
    (root / "evals.yaml").write_text(f"runs: {runs}\n")
    return root


def user_cfg(hc):
    """The project's own config as the eval sees it: the fake agent and the test checks."""
    return {"harness": "copilot", "checks": hc.cfg["checks"], "state_dir": str(hc.state),
            "runner": {"command": f"{sys.executable} {FAKE}", "call_timeout_seconds": 30},
            "infra": {"backoff_start_seconds": 0.01, "backoff_cap_seconds": 0.02},
            "openspec": hc.cfg["openspec"], "harnesses": {"copilot": {"usage": {"session_state_dir": str(hc.state / "sessions")}}}}


def run_suite(hc, **kw):
    return evals.run_suite(hc.repo, user_cfg(hc), log=lambda m: None, **kw)


def test_each_trial_is_a_fresh_full_run_judged_by_the_hidden_test(hc):
    make_suite(hc)
    hc.scenario()
    result = run_suite(hc)
    s = result["summary"]["base"]
    assert s["trials"] == 2 and s["passed"] == 2 and s["pass_rate"] == 1.0 and s["tasks"]["calc"] == {"passed": 2, "runs": 2}
    for row in result["trials"]:
        assert row["stop_reason"] == "completed" and row["accept"][0]["passed"] and row["calls"] >= 5
    assert Path(result["path"]).parent.name == "results" and json.loads(Path(result["path"]).read_text())["runs"] == 2
    plans = [c for c in hc.calls() if "Output **only** a JSON object matching" in c["prompt"]]
    assert len(plans) == 2                                                   # one planner call per trial
    assert "hidden_test" not in json.dumps(hc.calls())                       # no agent ever saw the hidden test
    assert not (hc.repo / "calc").exists()                                   # the project itself is untouched


def test_a_run_that_does_not_complete_fails_even_if_nothing_is_checked(hc):
    make_suite(hc, runs=1)
    hc.scenario(implementer_t1=[step(actions=[write("calc/__init__.py", ""), write("calc/add.py", ADD_BAD)])])
    [row] = run_suite(hc)["trials"]
    assert row["passed"] is False and row["stop_reason"] == "completed_with_blocked"


def test_variants_are_compared_with_a_noise_margin(hc):
    root = make_suite(hc, runs=2)
    (root / "variants" / "broken").mkdir(parents=True)
    (root / "variants" / "broken" / "config.yaml").write_text("checks:\n  - {name: build, cmd: 'exit 1'}\n")
    (root / "variants" / "with-notes" / "files").mkdir(parents=True)
    (root / "variants" / "with-notes" / "files" / "NOTES.md").write_text("notes for the agents\n")
    hc.scenario()
    result = run_suite(hc, variant_names=["base", "broken", "with-notes"])
    s = result["summary"]
    assert s["base"]["pass_rate"] == 1.0 and s["broken"]["pass_rate"] == 0.0 and s["with-notes"]["pass_rate"] == 1.0
    lines = "\n".join(evals.report_lines(s))
    assert "| calc | 2/2 | 0/2 | 2/2 |" in lines
    assert "broken vs base: -100 points — beyond noise" in lines
    assert "with-notes vs base: +0 points — within noise" in lines


def test_noise_margin_shrinks_with_more_runs():
    assert evals.noise(0.8, 10, 0.6, 10) > evals.noise(0.8, 100, 0.6, 100)
    assert evals.compare({"pass_rate": 0.8, "trials": 10}, {"pass_rate": 0.7, "trials": 10})["significant"] is False
    assert evals.compare({"pass_rate": 0.9, "trials": 200}, {"pass_rate": 0.7, "trials": 200})["significant"] is True


def test_list_new_and_broken_tasks(hc, capsys):
    run = lambda *a: hc.do(lambda: cli.main(["--repo", str(hc.repo), *a]))
    assert run("eval", "--list") == 1 and "eval --new" in capsys.readouterr().out
    assert run("eval", "--new", "Login Redirect") == 0
    d = hc.repo / "harness-evals" / "login-redirect"
    assert (d / "task.yaml").exists() and (d / "repo").is_dir() and "[check: test_login_redirect]" in (d / "change/specs/login-redirect/spec.md").read_text()
    assert run("eval", "--list") == 0                                         # the skeleton is complete…
    (d / "task.yaml").write_text("description: x\naccept: []\n")
    assert run("eval", "--list") == 1 and "no `accept` commands" in capsys.readouterr().out
    assert run("eval", "--all") == 1 and "Cannot run the evals: login-redirect" in capsys.readouterr().out


def test_cli_gate_against_a_baseline(hc, monkeypatch, capsys):
    make_suite(hc, runs=1)
    results = hc.repo / "harness-evals" / "results"
    results.mkdir()
    base = {"summary": {"base": {"trials": 40, "passed": 40, "pass_rate": 1.0, "tasks": {}}}}
    (results / "20260101-000000.json").write_text(json.dumps(base))
    cfg = dict(hc.cfg)
    cfg["_user"] = user_cfg(hc)
    monkeypatch.setattr(cli, "load_config", lambda repo, path=None: cfg)
    hc.scenario(implementer_t1=[step(actions=[write("calc/__init__.py", ""), write("calc/add.py", ADD_BAD)])])
    code = hc.do(lambda: cli.main(["--repo", str(hc.repo), "eval", "--baseline", "latest", "--gate"]))
    out = capsys.readouterr().out
    assert code == 2 and "GATE: base dropped 100 points" in out and "beyond noise" in out
    hc.scenario()
    code = hc.do(lambda: cli.main(["--repo", str(hc.repo), "eval", "--fail-below", "50"]))
    assert code == 0 and "| calc | 1/1 |" in capsys.readouterr().out


def test_git_source_at_a_commit(hc, tmp_path):
    import subprocess
    src = tmp_path / "upstream"
    src.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=src, check=True)
    (src / "README.md").write_text("v1\n")
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A"], cwd=src, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "v1"], cwd=src, check=True)
    first = subprocess.run(["git", "rev-parse", "HEAD"], cwd=src, capture_output=True, text=True).stdout.strip()
    (src / "README.md").write_text("v2\n")
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "v2"], cwd=src, check=True)
    root = make_suite(hc, runs=1)
    (root / "calc" / "task.yaml").write_text((root / "calc" / "task.yaml").read_text().replace(
        "source: repo", f"source: {{git: '{src}', ref: '{first}'}}"))
    [task] = evals.tasks(hc.repo)
    code = evals.prepare(task, {"name": "base", "dir": None, "config": {}}, user_cfg(hc), tmp_path / "w", tmp_path / "s")
    assert (code / "README.md").read_text() == "v1\n"
    assert (code / "openspec" / "changes" / "calc" / "semipilot" / "approval.json").exists()
    assert subprocess.run(["git", "status", "--porcelain"], cwd=code, capture_output=True, text=True).stdout == ""


def test_eval_alone_says_what_is_worth_measuring_and_what_it_costs(tmp_path, capsys):
    import json as _j, subprocess as _s
    from semipilot import cli, experiments
    repo = tmp_path / "r"
    _s.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    runs = repo / ".semipilot" / "runs" / "x"
    runs.mkdir(parents=True)
    (runs / "calls.jsonl").write_text("\n".join(_j.dumps(r) for r in [
        {"role": "gate-critic", "cost_usd": 1.5}, {"role": "planner", "cost_usd": 0.5}, {"role": "implementer", "cost_usd": 1.0}]))
    arch = repo / "openspec" / "changes" / "archive"
    for i, full in enumerate([True, False, False]):
        sp = arch / f"2026-12-1{i}-feat-{i}" / "semipilot"
        sp.mkdir(parents=True)
        name, data = ("implementation-progress.json", {"base_commit": "abc", "budget": {"cost_usd": 6.0}}) if full else \
                     ("verification.json", {"base_commit": "abc"})
        (sp / name).write_text(_j.dumps(data))
    assert cli.main(["--repo", str(repo), "eval"]) == 0
    out = capsys.readouterr().out
    assert "| Spec critic | 1 | $1.50 | 50% |" in out
    assert "`semipilot eval planner-sonnet`" in out and "About $" in out and "no-knowledge-layer*" in out  # no cards here
    a = experiments.advice(repo, {}, runs=2)
    e = a["experiments"][0]
    assert e["builds"] == 12 and e["usd"] == round(2 * 2 * 18.0 + 3 * experiments.HIDDEN_TEST_USD, 2)
    assert cli.main(["--repo", str(repo), "eval", "planner-sonnet"]) == 3                       # asks first: no terminal, no start


def test_the_verdict_says_what_to_do():
    from semipilot import experiments
    e = experiments.EXPERIMENTS[1]
    worse = {"base": {"pass_rate": 1.0, "trials": 20, "cost_usd_per_trial": 5.0}, e["id"]: {"pass_rate": 0.4, "trials": 20, "cost_usd_per_trial": 4.0}}
    assert experiments.verdict(e, worse).startswith("Don't make this change: 60 points fewer")
    same = {"base": {"pass_rate": 0.8, "trials": 6, "cost_usd_per_trial": 5.0}, e["id"]: {"pass_rate": 0.8, "trials": 6, "cost_usd_per_trial": 4.0}}
    assert "it is cheaper" in experiments.verdict(e, same)


def test_what_each_feature_cost(tmp_path):
    import json as _j
    from semipilot import experiments
    st = tmp_path / ".semipilot" / "stages"
    for name, created, cost, ids in (("old", "2026-12-17T10:00:00+00:00", None, ["add-old"]), ("new", "2026-12-18T10:00:00+00:00", 3.5, ["add-new"])):
        (st / name).mkdir(parents=True)
        (st / name / "stage.json").write_text(_j.dumps({"title": name, "created": created, "cost": cost, "minutes": 2, "status": "merged",
                                                        "changes": [{"id": ids[0], "risk": "medium"}]}))
    import datetime as dt
    t = dt.datetime.fromisoformat("2026-12-17T10:05:00+00:00").timestamp()
    for folder, cost in (("stage-1", 1.0), ("add-old-2026", 2.0), ("critique-add-old-2026", 0.5), ("add-new-2026", 9.0)):
        (tmp_path / ".semipilot" / "runs" / folder).mkdir(parents=True)
        (tmp_path / ".semipilot" / "runs" / folder / "calls.jsonl").write_text(_j.dumps({"at": t, "role": "x", "cost_usd": cost}))
    rows = experiments.per_feature(tmp_path)
    assert [(r["title"], r["usd"], r["estimated"]) for r in rows] == [("old", 3.5, True), ("new", 3.5, False)]


def test_kinds_of_work_come_from_the_label_or_the_files_and_are_never_made_up():
    from semipilot import categories
    from semipilot.config import load_defaults
    cfg = load_defaults()
    assert categories.of({"category": "ui", "expected_files": ["supabase/migrations/1.sql"]}, cfg) == "ui"
    assert categories.of({"category": "screens", "expected_files": ["src/app/today/page.tsx", "tests/today.test.tsx"]}, cfg) == "ui"
    assert categories.of({"expected_files": ["supabase/migrations/1.sql", "src/lib/x.ts", "supabase/seed.sql"]}, cfg) == "data"
    assert categories.of({"category": "other: emails", "expected_files": ["mail/send.go"]}, cfg) == "other: emails"
    assert categories.suggestions(["other: emails"] * 3 + ["other: pdf", "ui"]) == [("emails", 3)]
    assert "`ui`: screens" in categories.prompt_list(cfg)


def test_the_overview_counts_each_kind(tmp_path):
    import json as _j
    from semipilot import experiments
    from semipilot.config import load_defaults
    sp = tmp_path / "openspec" / "changes" / "archive" / "2026-12-18-add-x" / "semipilot"
    sp.mkdir(parents=True)
    (sp / "plan.json").write_text(_j.dumps({"tasks": [{"id": "T1", "expected_files": ["src/app/a/page.tsx"]},
                                                      {"id": "T2", "category": "data", "expected_files": ["x.sql"]}]}))
    (sp / "implementation-progress.json").write_text(_j.dumps({"tasks": [{"id": "T1", "status": "done", "attempts": 1},
                                                                         {"id": "T2", "status": "done", "attempts": 2}]}))
    runs = tmp_path / ".semipilot" / "runs" / "add-x-2026"
    runs.mkdir(parents=True)
    (runs / "calls.jsonl").write_text("\n".join(_j.dumps(r) for r in [
        {"label": "T1-attempt1", "role": "implementer", "model": "sonnet", "cost_usd": 0.2},
        {"label": "T2-attempt1", "role": "implementer", "model": "sonnet", "cost_usd": 0.3},
        {"label": "T2-attempt2", "role": "implementer", "model": "claude-opus-5-5", "cost_usd": 0.5}]))
    t = experiments.by_category(tmp_path, load_defaults())["table"]
    assert t["ui"] == {"pieces": 1, "first_try": 1, "stronger": 0, "usd": 0.2, "light": 0}
    assert t["data"]["first_try"] == 0 and t["data"]["stronger"] == 1 and round(t["data"]["usd"], 2) == 0.8
