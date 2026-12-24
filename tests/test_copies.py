"""0.12: a second request beside the one that is open, in a second copy of the project."""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

import test_chat
from conftest import step
from semipilot import chat, copies, hooks, stage as st
from semipilot.config import load_config
from test_chat import go, run
from test_stage import a_test, change, code, draft, scope, sh as _stage  # noqa: F401

SRC = str(Path(__file__).resolve().parents[1] / "src")


@pytest.fixture
def sh(tmp_path, monkeypatch):
    h = test_chat.StageHarness(tmp_path)
    monkeypatch.setenv("FAKE_FORGE_LOG", str(tmp_path / "forge.jsonl"))
    monkeypatch.setenv("PYTHONPATH", SRC)
    monkeypatch.delenv("CLAUDECODE", raising=False)
    h.cfg["copies"] = {"max": 2, "poll_seconds": 0.2}
    (h.repo / ".gitignore").write_text(".env*\nnode_modules/\n.semipilot/runs/\n__pycache__/\n")
    h.save_cfg()
    h.commit("config")
    h.git("push", "-q", "origin", "main")
    yield h
    for _, d in copies.all_(h.repo):
        if chat.alive(d):
            os.kill(chat.state(d)["pid"], signal.SIGKILL)


def second(sh):
    n, d = copies.make(sh.repo, load_config(sh.repo), lambda _: True)
    return d


def git(d, *a):
    return subprocess.run(["git", *a], cwd=d, check=True, capture_output=True, text=True).stdout.strip()


def pilot(sh, d, *answers, sleep=None):
    said, left = [], list(answers)

    def ask(prompt):
        said.append(prompt)
        if not left:
            raise st.NeedsPerson(prompt)
        return left.pop(0)
    p = st.Pilot(d, load_config(d), say=said.append, ask=ask, sleep_fn=sleep or sh.slept.append)
    p.said = said
    return p


def light(*fns):
    return {"SEMIPILOT LIGHT BUILD": [step(actions=[a_test(f), code(f)]) for f in fns]}


def named(title, *changes, **kw):
    s = scope(*changes, **kw)
    s["stdout"] = json.dumps({**json.loads(s["stdout"]), "title": title})
    return s


def merge(sh, branch):
    """On the forge: neither copy does it, and no local branch moves."""
    t = sh.repo.parent / "forge-clone"
    shutil.rmtree(t, ignore_errors=True)
    subprocess.run(["git", "clone", "-q", str(sh.bare), str(t)], check=True)
    for a in (["config", "user.email", "f@f"], ["config", "user.name", "f"], ["merge", "-q", "--squash", f"origin/{branch}"], ["commit", "-qm", f"merge {branch}"],
              ["push", "-q", "origin", "main"]):
        git(t, *a)


# ---------------------------------------------------------------- the copies themselves
def test_a_copy_is_found_numbered_used_again_and_taken_away(sh):
    assert copies.all_(sh.repo) == [(1, sh.repo.resolve())] and not copies.is_copy(sh.repo)
    d = second(sh)
    assert d.name == sh.repo.name + "-2" and copies.number(d) == 2 and copies.main(d) == sh.repo.resolve()
    assert copies.all_(d) == copies.all_(sh.repo) and copies.pick(sh.repo, 2) == d
    assert second(sh) == d                                                                  # free: the same one again
    with pytest.raises(copies.CopyError, match="every copy is in use"):
        copies.make(sh.repo, load_config(sh.repo), lambda _: False)
    with pytest.raises(copies.CopyError, match="no copy 3"):
        copies.pick(sh.repo, 3)
    subprocess.run(["git", "worktree", "add", "-q", "--detach", str(sh.repo.parent / "own")], cwd=sh.repo, check=True)
    assert len(copies.all_(sh.repo)) == 2                                                   # a worktree of the person is none of ours
    (d / ".semipilot/runs/build-1").mkdir()
    (d / ".semipilot/runs/build-1/calls.jsonl").write_text('{"cost_usd": 1}\n')
    (d / "x.py").write_text("")
    with pytest.raises(copies.CopyError, match="not committed"):
        copies.remove(d)
    (d / "x.py").unlink()
    copies.remove(d)
    assert not d.exists() and (sh.repo / ".semipilot/runs/build-1/calls.jsonl").exists() and len(copies.all_(sh.repo)) == 1


def test_no_second_copy_where_it_cannot_work(sh, tmp_path):
    cfg = load_config(sh.repo)
    for over, words in (({"private": True}, "private"), ({"copies": {"max": 1}}, "switched off")):
        with pytest.raises(copies.CopyError, match=words):
            copies.make(sh.repo, {**cfg, **over}, lambda _: True)
    other = sh.repo.parent / (sh.repo.name + "-2")
    other.mkdir()
    with pytest.raises(copies.CopyError, match="not a copy semiPilot made"):
        copies.make(sh.repo, cfg, lambda _: True)
    assert copies.all_(tmp_path) == [(1, tmp_path.resolve())]


def test_a_project_inside_a_bigger_repository(tmp_path):
    top, app = tmp_path / "big", tmp_path / "big/apps/web"
    (app / ".semipilot").mkdir(parents=True)
    (app / ".semipilot/config.yaml").write_text("harness: claude\n")
    for a in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t", "commit", "-qm", "x"]):
        git(top, *a)
    _, d = copies.make(app, load_config(app), lambda _: True)
    assert d == tmp_path.resolve() / "big-2/apps/web" and copies.main(d) == app.resolve()


def test_settings_and_packages_come_along_and_only_when_needed(sh):
    (sh.repo / ".env.local").write_text("KEY=1")
    (sh.repo / ".env.local.bak").write_text("old")
    (sh.repo / "package-lock.json").write_text("{}")
    (sh.repo / "node_modules/x").mkdir(parents=True)
    (sh.repo / "node_modules/x/index.js").write_text("1")
    sh.commit("lock")
    d, said = second(sh), []
    cfg = load_config(d)
    copies.prepare(d, cfg, said.append)
    assert (d / ".env.local").read_text() == "KEY=1" and not (d / ".env.local.bak").exists()
    assert (d / "node_modules/x/index.js").exists() and len(said) == 1
    copies.prepare(d, cfg, said.append)
    assert len(said) == 1
    (d / "package-lock.json").write_text('{"new": 1}')                                       # other packages: installed, not copied
    cfg["copies"]["setup"] = "echo installed > made"
    copies.prepare(d, cfg, said.append)
    assert (d / "made").exists() and len(said) == 2
    (d / "package-lock.json").write_text('{"new": 2}')
    cfg["copies"]["setup"] = "echo no network; exit 1"
    with pytest.raises(copies.CopyError, match="no network"):
        copies.prepare(d, cfg, said.append)


HOLD = ("import sys, time; sys.path.insert(0, {src!r}); from semipilot import copies\n"
        "with copies.turn({repo!r}, 'first'):\n    open({log!r}, 'a').write('in\\n'); time.sleep({t}); open({log!r}, 'a').write('out\\n')\n# semipilot")


def test_builds_take_turns_and_a_dead_one_loses_its_turn(sh, tmp_path):
    d, log = second(sh), tmp_path / "log"
    hold = lambda repo, t: subprocess.Popen([sys.executable, "-c", HOLD.format(src=SRC, repo=str(repo), log=str(log), t=t)])  # noqa: E731
    both = [hold(r, 0.3) for r in (sh.repo, d, sh.repo, d)]
    assert [p.wait(60) for p in both] == [0] * 4
    assert log.read_text().split() == ["in", "out"] * 4                                      # never two at a time
    p = hold(sh.repo, 60)
    while log.read_text().split()[-1] != "in":
        time.sleep(0.05)
    assert copies.building(d)["title"] == "first"
    p.kill()
    p.wait()
    told = []
    with copies.turn(d, "second", told.append):
        with copies.turn(d, "inside"):
            pass
        assert copies._mine
    assert told == [] and not list((sh.repo / ".git").glob(copies.LOCK + "*"))


# ---------------------------------------------------------------- two requests
def test_two_requests_side_by_side(sh):
    a, b = change("add", build="light"), change("mul", build="light")
    sh.agents([named("Adding", a), named("Multiplying", b)], [draft(a), draft(b)], first=light("mul", "add"))
    assert sh.say("add", "n")[0] == 3                                                        # worked out, not approved
    d = second(sh)
    p = pilot(sh, d, "y")
    assert sh.do(lambda: p.request("multiply")) == 0, p.said
    assert git(d, "branch", "--show-current") == "stage/multiplying" and "calc/mul.py" in git(d, "ls-files")
    assert pilot(sh, sh.repo).active().title == "Adding" and pilot(sh, d).active().title == "Multiplying"
    text = "\n".join(st.status_lines(sh.repo, load_config(sh.repo)))
    assert "Copy 1" in text and "Adding: waits for your approval" in text and "Multiplying: waits for your review" in text
    merge(sh, "stage/multiplying")
    p = pilot(sh, d)
    assert sh.do(p.go_on) == 0 and "Multiplying: merged." in "\n".join(p.said)                # `main` may be checked out elsewhere
    assert git(d, "rev-parse", "HEAD") == git(d, "rev-parse", "origin/main") and git(d, "branch", "--show-current") == ""
    assert chat.free(d)
    code_, out = sh.say(None, "y")                                                           # the first: brought up to date, then built
    assert code_ == 0, out
    assert {"calc/mul.py", "calc/add.py"} <= set(sh.files())
    read = json.loads((sh.repo / ".semipilot/runs/stage-adding.json").read_text())["changes"][0]["size"]
    assert read["files"] == 1 and "1 file" in out                                            # only its own code counts
    sh.git("checkout", "-q", "main")


def test_a_second_request_starts_from_main_while_main_is_checked_out(sh):
    a = change("add", build="light")
    sh.agents([scope(a)], [draft(a)], first=light("add"))
    d = second(sh)
    p = pilot(sh, d, "n")
    assert sh.do(lambda: p.request("add")) == 3 and sh.git("branch", "--show-current").strip() == "main"
    p = pilot(sh, d, "y")
    assert sh.do(p.drop) == 0
    assert git(d, "branch", "--show-current") == "" and pilot(sh, d).active() is None


def overlapping(sh, spec_critic=None):
    a, b = change("add", build="light"), change("mul", build="light")
    sh.agents([named("Adding", a), named("Multiplying", b)], [draft(a, area="math"), draft(b, area="math")], first=light("add", "mul"),
              **({"critic": spec_critic} if spec_critic else {}))
    assert sh.say("add", "y")[0] == 0                                                        # open, not merged
    return second(sh)


def critics(sh):
    return sum("Review the OpenSpec change" in c["prompt"] for c in sh.calls())


def test_the_same_files_wait_for_the_merge_and_the_specs_are_read_again(sh):
    d, slept = overlapping(sh), []

    def sleep(s):
        slept.append(s)
        if len(slept) == 3:
            assert pilot(sh, d).active().status == "approved" and not (d / "calc/mul.py").exists()
            merge(sh, "stage/adding")
    p = pilot(sh, d, "y", sleep=sleep)
    before = critics(sh)
    assert sh.do(lambda: p.request("multiply")) == 0, p.said
    out = "\n".join(map(str, p.said))
    assert "This one is built after that one is merged" in out and "openspec/specs/math/spec.md" in out
    assert 'Waiting: "Adding" changes the same files' in out and len(slept) >= 3
    assert critics(sh) - before == 2 and "Reading the specs once more" in out
    assert (d / "calc/add.py").exists() and (d / "calc/mul.py").exists()
    assert "1 file" in out and "test_add" in (d / "openspec/specs/math/spec.md").read_text()


def test_a_risky_plan_from_before_the_merge_does_not_undo_what_was_merged(sh):
    a, b = change("add", build="light"), change("mul", risk="medium")
    sh.agents([named("Adding", a), named("Multiplying", b)], [draft(a, area="math"), draft(b, area="math")], ["mul"], first=light("add"))
    assert sh.say("add", "y")[0] == 0
    d = second(sh)
    p = pilot(sh, d, "y", sleep=lambda s: merge(sh, "stage/adding") if "calc/add.py" not in git(d, "ls-tree", "-r", "--name-only", "origin/main") else None)
    assert sh.do(lambda: p.request("multiply")) == 0, p.said
    assert (d / "calc/add.py").exists() and (d / "tests/test_add.py").exists() and (d / "calc/mul.py").exists()
    rec = json.loads(next((d / "openspec/changes/archive").glob("*-add-mul/semipilot/record.json")).read_text())
    assert rec["stop_reason"] == "completed" and rec["drift"] == "none" and rec["tests"] == ["tests/test_mul.py"]
    changed = git(d, "diff", "--name-only", "origin/main", "HEAD").split()
    assert "calc/mul.py" in changed and "calc/add.py" not in changed


def test_specs_that_no_longer_fit_go_back_to_the_person(sh):
    ok, no = step(stdout="### SPEC-CRITIC: APPROVED\n"), step(stdout="### SPEC-CRITIC: REJECTED\nmul is there already\n")
    d = overlapping(sh, [ok, ok, no])
    p = pilot(sh, d, "y", "n", sleep=lambda s: merge(sh, "stage/adding"))
    assert sh.do(lambda: p.request("multiply")) == 3
    assert pilot(sh, d).active().status == "proposed" and "mul is there already" in "\n".join(map(str, p.said))
    assert not (d / "calc/mul.py").exists()


# ---------------------------------------------------------------- in the chat
def test_the_chat_leads_both(sh):
    a, b = change("add", build="light"), change("mul", build="light")
    sh.agents([named("Adding", a), named("Multiplying", b)], [draft(a), draft(b)], first=light("mul", "add"))
    p = go(sh, "start", "add")
    assert p["title"] == "Adding" and "others" not in p
    out = run(sh, "new", "multiply")
    assert out["copy"] == 2 and out["then"] == "run `semipilot chat wait --copy 2` in the background"
    q = run(sh, "wait", "--copy", "2")
    assert q["title"] == "Multiplying" and q["answer_with"] == 'semipilot chat approve "Multiplying" --copy 2'
    assert q["others"][0]["title"] == "Adding" and "Adding (copy 1): needs an answer from you" in q["show"]
    assert run(sh, "look")["title"] == "Adding" and chat.line(sh.repo) == "semiPilot is waiting for you"
    assert run(sh, "new", "a third")["why"].startswith("every copy is in use")
    assert run(sh, "approve", "Adding", "--copy", "2")["state"] == "refused"
    out = run(sh, "approve", "Multiplying", "--copy", "2")
    out = run(sh, "wait", "--copy", "2") if out["state"] == "working" else out
    assert out["state"] == "review" and out["title"] == "Multiplying", out
    assert run(sh, "look")["state"] == "asking"                                              # the first one still waits for its answer
    assert run(sh, "look", "--copy", "7")["state"] == "refused"


def test_a_free_project_is_used_before_a_second_copy(sh):
    a = change("add", build="light")
    sh.agents([scope(a)], [draft(a)], first=light("add"))
    out = run(sh, "new", "add")
    assert "copy" not in out and len(copies.all_(sh.repo)) == 1
    assert run(sh, "wait")["kind"] == "approve"


def test_the_copy_is_named_last_or_claude_code_would_not_ask(sh):
    r = subprocess.run([sys.executable, "-m", "semipilot", "chat", "--copy", "2", "approve", "x"], cwd=sh.repo, capture_output=True, text=True)
    assert r.returncode == 2 and "--copy comes last" in r.stderr
    assert "Bash(semipilot chat approve *)" in hooks.ASK


def test_the_terminal_command(sh):
    a, b = change("add", build="light"), change("mul", build="light")
    sh.agents([named("Adding", a), named("Multiplying", b)], [draft(a), draft(b)], first=light("mul", "add"))
    assert sh.say("add", "n")[0] == 3
    cli = lambda *x: subprocess.run([sys.executable, "-m", "semipilot", *x], cwd=sh.repo, capture_output=True, text=True, stdin=subprocess.DEVNULL)  # noqa: E731
    r = cli("new", "multiply", "too")
    assert r.returncode == 3 and "goes into the second copy" in r.stdout and "Multiplying" in r.stdout, r.stdout + r.stderr
    assert "2  " in cli("copies").stdout and "in use" in cli("copies").stdout
    assert "is in use" in cli("copies", "--remove", "2").stdout
    d = copies.pick(sh.repo, 2)
    p = pilot(sh, d, "y")
    assert p.drop() == 0
    assert "is gone" in cli("copies", "--remove", "2").stdout and not d.exists()
