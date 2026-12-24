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
    assert size.too_big(tmp_path, cfg(), 8) == ""
    assert "9 tasks." in size.too_big(tmp_path, cfg(), 9)
    d = tmp_path / ".semipilot/stages/a"
    d.mkdir(parents=True)
    d.joinpath("stage.json").write_text(json.dumps({"changes": [{"status": "done", "tasks": 2, "size": {"read": 500}}, {"status": "stuck"}]}))
    assert "about 1,200 lines of code" in size.too_big(tmp_path, cfg(), 5)
    assert size.too_big(tmp_path, cfg(), 4) == ""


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
