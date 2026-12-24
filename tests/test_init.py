from semipilot import __version__
import json
import subprocess
import sys
from pathlib import Path

from semipilot.cli import main
from semipilot.detect import detect
from semipilot.initcmd import init


def mkrepo(tmp_path: Path, files: dict) -> Path:
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    for name, content in files.items():
        p = repo / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    return repo


def test_detect_node_vitest(tmp_path):
    repo = mkrepo(tmp_path, {"package.json": json.dumps({"scripts": {"lint": "eslint .", "build": "tsc"}, "devDependencies": {"vitest": "1"}}),
                             "tsconfig.json": "{}"})
    d = detect(repo)
    assert d.stack == "node"
    names = [c["name"] for c in d.checks]
    assert names == ["lint", "typecheck", "tests", "build"]
    assert "{task_tests}" in next(c["cmd"] for c in d.checks if c["name"] == "tests")
    assert next(c["cmd"] for c in d.checks if c["name"] == "typecheck") == "npx tsc --noEmit"


def test_detect_python(tmp_path):
    repo = mkrepo(tmp_path, {"pyproject.toml": "[tool.ruff]\nline-length = 100\n[tool.mypy]\nstrict = true\n"})
    d = detect(repo)
    assert [c["name"] for c in d.checks] == ["lint", "typecheck", "tests"]


def test_detect_unknown_leaves_todo(tmp_path):
    repo = mkrepo(tmp_path, {"main.rs": ""})
    d = detect(repo)
    assert d.checks[0]["cmd"].startswith("# TODO")
    assert d.notes


SKILL_NAMES = ["semipilot", "semipilot-knowledge", "semipilot-review", "semipilot-spec-critic"]


def test_init_writes_only_what_is_needed_and_never_overwrites(tmp_path):
    repo = mkrepo(tmp_path, {"pyproject.toml": "[project]\nname='x'\n", ".github/copilot-instructions.md": "# mine\n"})
    d, report, info = init(repo, harness="copilot", knowledge=False)
    written = sorted(str(p.relative_to(repo)) for a, p in report if a == "write")
    assert written == sorted([".semipilot/config.yaml", ".semipilot/.gitignore", ".gitattributes"] + [f".agents/skills/{n}" for n in SKILL_NAMES])
    assert info["harness"] == "copilot" and info["instructions"] == ".github/copilot-instructions.md"
    assert (repo / ".github/copilot-instructions.md").read_text() == "# mine\n"  # yours, untouched
    assert not (repo / "AGENTS.md").exists()  # an instructions file already exists
    assert not (repo / ".github/agents").exists() and not (repo / ".github/prompts").exists()  # v0.1 files are gone
    assert "harness: copilot" in (repo / ".semipilot/config.yaml").read_text()
    assert (repo / ".agents/skills/semipilot-knowledge/scripts/kb.py").exists()
    (repo / ".semipilot/config.yaml").write_text("checks: []\n")
    init(repo, knowledge=False)
    assert (repo / ".semipilot/config.yaml").read_text() == "checks: []\n"  # re-run is a no-op


def test_init_installs_the_knowledge_layer_and_keeps_its_script_current(tmp_path):
    repo = mkrepo(tmp_path, {"pyproject.toml": "[project]\nname='x'\n"})
    init(repo, harness="claude")
    kb, vocab = repo / "scripts/kb/kb.py", repo / "docs/cards/_vocabulary.md"
    assert kb.exists() and vocab.exists() and "knowledge-router" in (repo / "AGENTS.md").read_text()
    r = subprocess.run([sys.executable, str(kb), "validate"], cwd=repo, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr                        # healthy before the first card exists
    kb.write_text("# an older version\n")
    vocab.write_text(vocab.read_text() + "- `billing` — invoices\n")
    d, report, info = init(repo)
    assert "def " in kb.read_text() and "`billing`" in vocab.read_text()  # the script is ours, the words are yours
    assert ("update", kb) in report


def test_init_leaves_the_knowledge_layer_out_in_private_mode(tmp_path):
    repo = mkrepo(tmp_path, {"pyproject.toml": ""})
    init(repo, harness="claude", private=True)
    assert not (repo / "scripts/kb").exists() and not (repo / "docs").exists()


def test_init_removes_the_skills_that_are_gone(tmp_path):
    repo = mkrepo(tmp_path, {"pyproject.toml": "", ".claude/skills/semipilot-run/SKILL.md": "x",
                             ".claude/skills/my-own/SKILL.md": "x"})
    d, report, info = init(repo, harness="claude")
    assert ("remove", repo / ".claude/skills/semipilot-run") in report
    assert (repo / ".claude/skills/my-own/SKILL.md").exists()


def test_init_for_claude_code(tmp_path):
    repo = mkrepo(tmp_path, {"package.json": json.dumps({"scripts": {"test": "jest", "build": "tsc"}, "devDependencies": {"jest": "29"}})})
    d, report, info = init(repo, harness="claude-code")
    assert info["harness"] == "claude"
    assert all((repo / ".claude/skills" / n / "SKILL.md").exists() for n in SKILL_NAMES)
    assert not (repo / ".agents").exists()
    agents = (repo / "AGENTS.md").read_text()  # no instructions file yet → AGENTS.md, read by Claude Code and Copilot
    assert "npx jest" in agents and "{{TODO" in agents and "{{BUILD}}" not in agents
    assert not (repo / "CLAUDE.md").exists()  # Claude Code reads AGENTS.md when there is no CLAUDE.md


def test_init_claude_with_only_copilot_instructions_gets_a_claude_md_pointer(tmp_path):
    repo = mkrepo(tmp_path, {".github/copilot-instructions.md": "# ours\n"})
    init(repo, harness="claude")
    assert (repo / "CLAUDE.md").read_text().split() == ["@AGENTS.md", "@.github/copilot-instructions.md"]


def test_init_skills_for_both_chats_and_switching_harness(tmp_path):
    repo = mkrepo(tmp_path, {"pyproject.toml": ""})
    d, report, info = init(repo, harness="copilot", skills_for=["copilot", "claude"])
    assert (repo / ".agents/skills/semipilot-spec-critic/SKILL.md").exists() and (repo / ".claude/skills/semipilot-spec-critic/SKILL.md").exists()
    assert any("twice" in n for n in info["notes"])
    d, report, info = init(repo, harness="claude")  # existing config: only the harness line changes
    assert "harness: claude" in (repo / ".semipilot/config.yaml").read_text()
    assert ("update", repo / ".semipilot/config.yaml") in report


def test_init_notes_legacy_v01_files(tmp_path):
    repo = mkrepo(tmp_path, {".github/agents/pilotinloop-planner.agent.md": "x", ".github/prompts/refine-requirements.prompt.md": "x"})
    d, report, info = init(repo, harness="copilot")
    assert any("pilotinloop-planner.agent.md is no longer used" in n for n in info["notes"])
    assert (repo / ".github/agents/pilotinloop-planner.agent.md").exists()  # noted, never deleted


def test_cli_init_and_status(tmp_path, capsys):
    repo = mkrepo(tmp_path, {"pyproject.toml": "[project]\nname='x'\n"})
    assert main(["--repo", str(repo), "init"]) == 0
    assert "detected: python" in capsys.readouterr().out
    assert main(["--repo", str(repo), "status"]) == 0
    assert "Nothing is being built" in capsys.readouterr().out
    change = repo / "openspec/changes/hello"
    change.mkdir(parents=True)
    (change / ".openspec.yaml").write_text("schema: semipilot\n")
    (change / "proposal.md").write_text("# Proposal: Hello\n")
    main(["--repo", str(repo), "status"])
    assert "planned: a proposal, no tasks yet" in capsys.readouterr().out
    assert main(["--repo", str(repo), "doctor", "--offline"]) in (0, 1)


def test_init_here_and_root_discovery_in_a_subfolder(tmp_path, capsys, monkeypatch):
    from semipilot.cli import find_repo
    repo = mkrepo(tmp_path, {"apps/web/index.js": "", "apps/api/package.json": json.dumps({"scripts": {"test": "vitest"}, "devDependencies": {"vitest": "1"}})})
    api = repo / "apps" / "api"
    # before init: the git root is the only root there is
    assert find_repo(api) == repo
    monkeypatch.chdir(api)
    assert main(["init", "--here"]) == 0
    out = capsys.readouterr().out
    assert "semipilot init → api" in out
    assert (api / ".semipilot" / "config.yaml").exists()
    assert any((api / d / "semipilot-spec-critic" / "SKILL.md").exists() for d in (".agents/skills", ".claude/skills"))
    assert not (repo / ".semipilot").exists() and not (repo / ".agents").exists() and not (repo / ".claude").exists()
    # after init: found from anywhere inside the project, and the git root is still not it
    (api / "src").mkdir()
    assert find_repo(api / "src") == api
    assert find_repo(repo / "apps" / "web") == repo
    monkeypatch.chdir(api / "src")
    assert main(["status"]) == 0


def test_rerun_refreshes_skills_from_another_version_but_never_the_config(tmp_path):
    repo = mkrepo(tmp_path, {"pyproject.toml": ""})
    init(repo, harness="claude")
    skill = repo / ".claude/skills/semipilot-spec-critic/SKILL.md"
    skill.write_text(skill.read_text().replace(f'version: "{__version__}"', 'version: "0.1.9"'))
    (repo / ".semipilot/config.yaml").write_text("harness: claude\nchecks: [{name: t, cmd: x}]\n")
    d, report, info = init(repo, force=True)
    assert ("update", repo / ".claude/skills/semipilot-spec-critic") in report
    assert f'version: "{__version__}"' in skill.read_text()
    assert (repo / ".semipilot/config.yaml").read_text() == "harness: claude\nchecks: [{name: t, cmd: x}]\n"
    d, report, info = init(repo)
    assert ("skip", repo / ".claude/skills/semipilot-spec-critic") in report  # current version: kept


def test_init_never_downgrades_newer_skills(tmp_path):
    repo = mkrepo(tmp_path, {"pyproject.toml": ""})
    init(repo, harness="claude")
    skill = repo / ".claude/skills/semipilot-knowledge/SKILL.md"
    skill.write_text(skill.read_text().replace(f'version: "{__version__}"', 'version: "9.9.0"'))
    d, report, info = init(repo)
    assert ("skip", repo / ".claude/skills/semipilot-knowledge") in report and 'version: "9.9.0"' in skill.read_text()


def test_init_sets_up_openspec_when_its_cli_is_there(tmp_path, monkeypatch):
    from semipilot import initcmd
    repo = mkrepo(tmp_path, {"pyproject.toml": ""})

    def fake(r):
        (r / "openspec").mkdir()
        (r / "openspec" / "config.yaml").write_text("schema: spec-driven\n")
        return True
    monkeypatch.setattr(initcmd, "init_openspec", fake)
    d, report, info = init(repo, harness="claude")
    assert info["openspec"] and ("write", repo / "openspec") in report
    assert (repo / "openspec/schemas/semipilot/schema.yaml").exists()
    assert "schema: semipilot" in (repo / "openspec/config.yaml").read_text()


def test_the_first_commit_after_init_passes_the_commit_hook(tmp_path):
    repo = mkrepo(tmp_path, {"pyproject.toml": ""})
    init(repo, harness="claude")
    git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=repo, capture_output=True, text=True)
    git("config", "core.hooksPath", ".githooks")
    git("add", "-A")
    r = git("commit", "-m", "setup")
    assert r.returncode == 0, r.stdout + r.stderr


def test_openspec_is_pointed_at_the_problem_statement_once(tmp_path):
    from semipilot.initcmd import set_product_context
    cfg = tmp_path / "openspec" / "config.yaml"
    cfg.parent.mkdir()
    cfg.write_text("schema: semipilot\n")
    assert set_product_context(tmp_path, "docs/problem-statement.md", "docs/product/journey.md")
    text = cfg.read_text()
    assert text.startswith("schema: semipilot\n") and "context: |" in text and "docs/product/journey.md" in text
    assert not set_product_context(tmp_path, "a", "b") and cfg.read_text() == text          # a context of their own stays
    import yaml
    assert "What Changes" in yaml.safe_load(text)["context"]


def test_one_word_that_names_an_openspec_change_is_a_request(tmp_path, monkeypatch):
    from semipilot import cli
    (tmp_path / ".git").mkdir()
    (tmp_path / "openspec/changes/add-export").mkdir(parents=True)
    (tmp_path / "openspec/changes/add-export/proposal.md").write_text("# Proposal: Export\n")
    monkeypatch.chdir(tmp_path)
    assert cli.request_text(["add-export"], {"init"}) == "add-export"
    import pytest
    with pytest.raises(SystemExit):
        cli.request_text(["add-exprot"], {"init"})
