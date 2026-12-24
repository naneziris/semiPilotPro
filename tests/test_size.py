"""How much a person has to read (size.py), and the limits a stage keeps."""
import json
import subprocess

import pytest

from semipilot import size
from semipilot.config import load_defaults
from test_stage import a_test, change, code, draft, scope, step, write  # noqa: F401
from test_stage import sh  # noqa: F401


def limits(sh, **kw):  # noqa: F811
    sh.cfg["size"] = kw
    sh.save_cfg()
    sh.commit("limits")


@pytest.fixture
def repo(tmp_path):
    def git(*a):
        return subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True, text=True).stdout.strip()

    def commit(files):
        for f, n in files.items():
            (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / f).write_text("".join(f"line {i}\n" for i in range(n)) if isinstance(n, int) else n)
        git("add", "-A")
        git("commit", "-qm", "x")
        return git("rev-parse", "HEAD")
    git("init", "-q")
    git("config", "user.email", "a@b.c")
    git("config", "user.name", "t")
    commit.git, commit.root = git, tmp_path
    return commit


def cfg(**over):
    c = load_defaults()
    c["tests"]["patterns"] = ["**/*.test.tsx"]
    c["size"].update(over)
    return c


def test_only_code_counts(repo):
    a = repo({"README.md": 1, ".gitattributes": "api/client.ts linguist-generated\n"})
    b = repo({"src/App.tsx": 40, "src/[id]/page é.tsx": 5, "src/App.test.tsx": 70, "openspec/changes/x/proposal.md": 30, "docs/a.md": 3,
              "package-lock.json": 900, "web/pnpm-lock.yaml": 100, "api/client.ts": 500})
    m = size.measure(repo.root, a, b, cfg())
    assert m == {"read": 45, "files": 2, "tests": 70, "docs": 33, "generated": 1500, "largest": ["src/App.tsx", "src/[id]/page é.tsx"]}
    assert size.sentence(m) == ("45 lines of code to read, in 2 files. Not line by line: 70 of tests, 33 of specs and notes, 1,500 of "
                                "generated files.")
    assert size.over(m, cfg()) == "" and "`src/App.tsx`" in size.over(m, cfg(max_lines=44)) and size.over(m, cfg(max_lines=0)) == ""


def test_a_moved_file_is_not_read_again(repo):
    a = repo({"src/a.ts": 200, "src/b.ts": 1})
    repo.git("mv", "src/a.ts", "src/c.ts")
    assert size.measure(repo.root, a, repo({"src/b.ts": 2}), cfg())["read"] == 1


def test_the_warning_uses_tasks_then_what_was_built_before(tmp_path):
    assert size.too_big(tmp_path, cfg(), 6) == ""
    assert "7 tasks." in size.too_big(tmp_path, cfg(), 7) and size.split_first(tmp_path, cfg(), 7) == ("7 tasks", 6)
    d = tmp_path / ".semipilot/stages/a"
    d.mkdir(parents=True)
    d.joinpath("stage.json").write_text(json.dumps({"changes": [{"status": "done", "tasks": 2, "size": {"read": 500}}, {"status": "stuck"}]}))
    assert "about 1,200 lines of code" in size.too_big(tmp_path, cfg(max_lines=1000), 5)
    assert size.too_big(tmp_path, cfg(max_lines=1000), 4) == ""
    assert size.split_first(tmp_path, cfg(), 3) is None and size.split_first(tmp_path, cfg(), 4)[1] == 2  # 1,000 lines of at most 500


def test_a_fix_is_compared_with_fixes(tmp_path):
    d = tmp_path / ".semipilot/stages/a"
    d.mkdir(parents=True)
    done = [("feat", 4, 939, 1965), ("feat", 3, 546, 1156), ("fix", 2, 52, 490), ("fix", 4, 183, 828), ("fix", 6, 268, 1240)]
    d.joinpath("stage.json").write_text(json.dumps({"changes": [{"status": "done", "kind": k, "tasks": t, "size": {"read": r, "tests": x}}
                                                                for k, t, r, x in done]}))
    assert round(size.lines_per_task(tmp_path)) == 212 and round(size.lines_per_task(tmp_path, fix=True)) == 42
    assert size.split_first(tmp_path, cfg(), 4) and not size.split_first(tmp_path, cfg(), 4, fix=True)
    text = size.expected(tmp_path, 2, 0, 150, 100)
    assert round(size.tests_per_line(tmp_path), 1) == 2.1 and round(size.tests_per_line(tmp_path, fix=True), 1) == 5.1
    assert "400 of code to read" in text and "900 of tests" in text and "400 of specs and notes" in text
    assert size.expected(tmp_path / "new", 2, 0, 1, 1) == "" and "300 of code" in size.expected(tmp_path / "new", 2, 300, 1, 1)
    assert size.text_lines("a\n\n" + "x" * 600) == 6


def test_gitattributes_keeps_what_is_yours(tmp_path):
    f = tmp_path / ".gitattributes"
    f.write_text("*.png binary")
    assert size.write_gitattributes(tmp_path) == "update" and size.write_gitattributes(tmp_path) == "skip"
    text = f.read_text()
    assert text.startswith("*.png binary\n\n# semiPilot") and "openspec/** linguist-generated gitlab-generated" in text
    f.write_text(text.replace("openspec/**", "old/**") + "*.pdf binary\n")
    assert size.write_gitattributes(tmp_path) == "update"
    assert "old/**" not in f.read_text() and f.read_text().endswith("*.pdf binary\n")


def long(fn, n=60):
    from test_stage import OPS
    return write(f"calc/{fn}.py", f"def {fn}(a, b):\n    return a {OPS[fn][0]} b\n" + "".join(f"# {i}\n" for i in range(n)))


def test_a_stage_stops_before_the_request_is_too_long_to_read(sh):  # noqa: F811
    a, b = change("add", build="light"), change("mul", build="light")
    limits(sh, max_lines=100)
    sh.agents([scope(a, b)], [draft(a, b)], [],
              first={"SEMIPILOT LIGHT BUILD": [step(actions=[a_test("add"), long("add")]), step(actions=[a_test("mul"), long("mul")])]})
    code_, out = sh.say("a calculator", "y")
    assert code_ == 0 and "1 of 2 changes built" in out and "left out, the request has 62 lines of code to read already" in out, out
    assert "To review: 62 lines of code to read, in 1 file." in out
    s = json.loads(next(sh.repo.glob(".semipilot/stages/*/stage.json")).read_text())
    assert [c["status"] for c in s["changes"]] == ["done", "skipped"] and s["changes"][0]["size"]["read"] == 62


def test_the_warning_comes_before_the_yes(sh):  # noqa: F811
    a = change("add", build="light")
    limits(sh, max_tasks=0, max_lines=0)
    sh.agents([scope(a)], [draft(a)], [])
    _, out = sh.say("add", "n")
    assert "a lot to review" not in out
    d = sh.repo / ".semipilot/stages/old"
    d.mkdir(parents=True)
    d.joinpath("stage.json").write_text(json.dumps({"status": "dropped", "changes": [{"status": "done", "tasks": 1, "size": {"read": 5000}}]}))
    from semipilot.config import load_config
    from semipilot.stage import Pilot
    p = Pilot(sh.repo, load_config(sh.repo), say=lambda *_: None)
    p.cfg["size"]["max_lines"] = 1000
    p.s = p.active()
    data = p.proposal_data([])
    assert "This will be a lot to review" in data["too_big"] and any("a lot to review" in l for l in p.proposal())
    from semipilot import chatshow
    assert "Make it smaller" in chatshow.proposal(data)[1] and "**Too big?**" in "\n".join(chatshow.proposal(data)[0])


# ---------------------------------------------------------------- 0.10: smaller before it is built
def test_a_split_that_is_too_big_goes_back_before_anything_is_written(sh):  # noqa: F811
    a, b = change("add", build="light", lines=300), change("mul", build="light", lines=250)
    sh.agents([scope(a, b), scope(a, later=[{"title": "mul", "summary": "multiply"}])], [draft(a)], [])
    code_, out = sh.say("a calculator", "n")
    asked = [c["prompt"] for c in sh.calls() if "SEMIPILOT SCOPE" in c["prompt"]]
    assert code_ == 3 and len(asked) == 2 and "about 550 lines of code (300, 250); one request has at most 500" in asked[1], out
    assert "Later: mul" in out and "300 of code to read" in out


def test_a_limit_never_stops_a_stage(sh):  # noqa: F811
    a = change("add", build="light", lines=5000)
    sh.agents([scope(a)], [draft(a)], [])
    code_, out = sh.say("add", "n")
    assert code_ == 3 and "5,000 of code to read" in out and "Approve?" in out, out


def test_a_change_with_too_many_tasks_is_shortened_once(sh):  # noqa: F811
    a = change("add", build="light")
    big = draft(a)
    tasks = next(x for x in big["actions"] if x["write"].endswith("tasks.md"))
    tasks["content"] = "# Tasks\n\n- [ ] 1.1 Add add; verify test_add passes\n" + "".join(f"- [ ] 1.{i} More\n" for i in range(2, 10))
    small = draft(a)
    small["stdout"] = "DRAFTED\nLATER: Undo a sum: a person can take back the last sum\n"
    sh.agents([scope(a)], [big, small], [])
    code_, out = sh.say("add", "n")
    asked = [c["prompt"] for c in sh.calls() if "SEMIPILOT DRAFT" in c["prompt"]]
    assert code_ == 3 and len(asked) == 2 and "This is too much for one request: 9 tasks" in asked[1] and "at most 6 tasks" in asked[1], out
    assert "Later: Undo a sum" in out


def test_long_text_is_shortened_once_and_then_left(sh):  # noqa: F811
    a = change("add", build="light")
    long_ = draft(a)
    long_["actions"][0]["content"] += "\nMore about it.\n" * 200
    sh.agents([scope(a)], [long_, long_], [])
    code_, out = sh.say("add", "n")
    asked = [c["prompt"] for c in sh.calls() if "SEMIPILOT DRAFT" in c["prompt"]]
    assert code_ == 3 and len(asked) == 2 and "lines together; at most 120" in asked[1] and "Approve?" in out, out


def test_what_was_not_built_is_not_in_the_request_and_comes_back(sh):  # noqa: F811
    a, b = change("add", build="light"), change("mul", build="light")
    limits(sh, max_lines=100)
    sh.git("push", "-q", "origin", "main")
    sh.agents([scope(a, b), scope(b)], [draft(a, b), step(stdout="DRAFTED")], [],
              first={"SEMIPILOT LIGHT BUILD": [step(actions=[a_test("add"), long("add")]), step(actions=[a_test("mul"), code("mul")])]})
    code_, out = sh.say("a calculator", "y")
    assert code_ == 0 and "1 of 2 changes built" in out, out
    assert not [f for f in sh.files() if "add-mul" in f]
    assert (sh.repo / ".semipilot/runs/drafts/add-mul/proposal.md").exists()
    assert sh.git("status", "--porcelain").strip() == ""
    sh.merge()
    code_, out = sh.say(None, "y", "y")
    assert code_ == 0 and "1 of 1 change built" in out, out                                 # the drafter had nothing left to write
    assert [f for f in sh.files() if "archive" in f and "add-mul/proposal.md" in f]
    assert not (sh.repo / ".semipilot/runs/drafts/add-mul").exists()
