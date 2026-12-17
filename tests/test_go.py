"""`semipilot go` does the next step wherever you stand: after any kind of merge, for a change built in the chat, for a
change a goal built in its worktree, and from the base branch — and no message sends you to another command."""
import shutil

import pytest

from conftest import FEATURE, step
from semipilot import cli, goal as gm, openspec as osm
from semipilot.config import Layout
from test_forge import with_forge
from test_goal import three, write_goal  # noqa: F401 (fixture)
from test_interactive import build_in_chat, set_proposal, verify


def go(hs, *args):
    return hs.do(lambda: cli.main(["--repo", str(hs.repo), "go", *args]))


@pytest.fixture
def ready(hsc, monkeypatch):
    monkeypatch.setattr(cli, "load_config", lambda repo, path=None: hsc.cfg)
    hsc.cfg["openspec"]["eval_on_archive"] = False
    hsc.cfg["forge"]["provider"] = "none"
    hsc.scenario()
    return hsc


def is_archived(hs):
    return osm.find(hs.repo, FEATURE).archived


def land(hs, branch, how):
    hs.git("checkout", "-q", "main")
    if how == "merge":
        hs.git("merge", "-q", "--no-ff", "-m", "merge", branch)
    elif how == "squash":
        hs.git("merge", "-q", "--squash", branch)
        hs.git("commit", "-qm", "squashed")
    elif how == "squash, branch deleted":
        land(hs, branch, "squash")
        hs.git("branch", "-D", branch)
    elif how == "rebase":
        hs.git("commit", "-q", "--allow-empty", "-m", "someone else's work")
        hs.git("cherry-pick", f"main~1..{branch}")


LANDINGS = ["merge", "squash", "squash, branch deleted", "rebase"]


# ---------------------------------------------------------------- after the merge
@pytest.mark.parametrize("how", LANDINGS)
def test_go_archives_a_run_after_any_kind_of_merge(ready, capsys, how):
    assert go(ready) == 0
    land(ready, "feat/calc", how)
    capsys.readouterr()
    assert cli.feature_state(Layout(ready.repo), FEATURE, ready.cfg) == ("merged, not archived yet", "semipilot go calc")
    assert go(ready) == 0                                        # no id needed: it is the one change with a next step
    assert "calc: merged — archiving it" in capsys.readouterr().out
    assert is_archived(ready)
    assert go(ready, FEATURE) == 0
    assert "archived — nothing left to do" in capsys.readouterr().out


def test_go_archives_a_squashed_run_that_has_an_open_request(ready, monkeypatch, tmp_path, capsys):
    with_forge(ready, monkeypatch, tmp_path)
    assert go(ready) == 0 and go(ready) == 0
    assert "Opened: https://forge.example" in capsys.readouterr().out
    ready.git("checkout", "-q", "main")
    assert go(ready, FEATURE) == 0                               # not merged yet: says so, archives nothing
    out = capsys.readouterr().out
    assert "request open" in out and "semipilot archive calc" in out and not is_archived(ready)
    assert ready.git("rev-parse", "--abbrev-ref", "HEAD").strip() == "main"
    land(ready, "feat/calc", "squash")
    assert go(ready, FEATURE) == 0
    assert is_archived(ready)


def test_go_does_not_archive_on_another_branch(ready, capsys):
    assert go(ready) == 0
    ready.git("checkout", "-qb", "elsewhere")                    # has the work, but is not the base branch
    assert go(ready, FEATURE) == 0
    assert "merge feat/calc" in capsys.readouterr().out and not is_archived(ready)


# ---------------------------------------------------------------- built in the chat
@pytest.mark.parametrize("how", LANDINGS)
def test_go_archives_a_change_built_in_the_chat(ready, capsys, how):
    set_proposal(ready, delivery="interactive")
    build_in_chat(ready)
    verify(ready)
    ready.git("add", "-A")
    ready.git("commit", "-qm", "verification")
    assert go(ready, FEATURE) == 3                               # crashed here in 0.6.0: 'bool' is not callable
    assert "merge, then `semipilot go calc` on the base branch" in capsys.readouterr().out
    land(ready, "work/calc", how)
    assert go(ready) == 0
    assert is_archived(ready)


def test_a_verification_without_its_work_is_not_archived(ready):
    """The record alone on the base branch (no code, or only part of it) proves nothing."""
    set_proposal(ready, delivery="interactive")
    build_in_chat(ready)
    verify(ready)
    ready.git("add", "-A")
    ready.git("commit", "-qm", "verification")
    ready.git("checkout", "-q", "main")
    ready.git("checkout", "work/calc", "--", "openspec", "calc/add.py")
    ready.git("commit", "-qm", "the record and half of the work")
    assert go(ready, FEATURE) == 1 and not is_archived(ready)


# ---------------------------------------------------------------- built by a goal, in its own worktree
def test_go_archives_a_goals_change_in_your_checkout(three, capsys):  # noqa: F811
    import yaml
    for cid in ("calc-b", "calc-c"):
        shutil.rmtree(three.repo / "openspec" / "changes" / cid)
    three.cfg["openspec"]["eval_on_archive"] = False
    three.cfg["forge"]["provider"] = "none"
    (three.repo / ".semipilot" / "config.yaml").write_text(yaml.safe_dump(
        {k: v for k, v in three.cfg.items() if not k.startswith("_")}))
    write_goal(three, [{"id": "calc", "touches": ["calc/**", "tests/**"]}])
    gm.approve(gm.load(three.repo, "g1"))
    three.git("add", "-A")
    three.git("commit", "-qm", "approve")
    main = lambda *a: three.do(lambda: cli.main(["--repo", str(three.repo), *a]))
    assert main("goal", "run", "g1", "--poll", "0.3") == 0
    assert main("go", "calc") == 0 and not is_archived(three)    # done, not merged
    three.git("merge", "-q", "--squash", "feat/calc")
    three.git("commit", "-qm", "squashed")
    assert main("go", "calc") == 0
    assert is_archived(three)


# ---------------------------------------------------------------- from the base branch
def test_go_continues_a_stopped_run_from_the_base_branch(ready, capsys):
    ready.scenario(implementer_t1=[step(exit=1, stderr=ready.err["quota"])])
    go(ready)
    assert "semipilot go calc" in capsys.readouterr().out
    ready.git("checkout", "-q", "main")
    ready.scenario()
    assert go(ready) == 0                                        # used to refuse: "already has a run on branch"
    assert ready.progress()["stop_reason"] == "completed"


# ---------------------------------------------------------------- what the messages say
def test_messages_name_the_two_commands(ready, capsys):
    for reason, (_, nxt) in cli.NEXT_STEP.items():
        assert "semipilot go" in nxt, reason
        assert not any(old in nxt for old in ("semipilot run", "semipilot resume", "semipilot approve")), reason
    cli.main(["--repo", str(ready.repo), "init"])
    out = capsys.readouterr().out
    assert "/semipilot <what you want>" in out and "semipilot go" in out
    assert "spec-critic" not in out.split("Next:")[1] and "semipilot run" not in out
