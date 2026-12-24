"""update.py: a downloaded folder next to a project brings the command and the project to its version."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

from semipilot import __version__

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.name == "nt", reason="the shell launcher")


@pytest.fixture
def up():
    spec = importlib.util.spec_from_file_location("update_script", ROOT / "update.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def git(repo, *a):
    return subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def place(tmp_path, monkeypatch):
    """A home, a PATH of its own, and Projects/projectA with the skills of an older version."""
    home, a = tmp_path / "home", tmp_path / "Projects/projectA"
    (home / ".local/bin").mkdir(parents=True)
    a.mkdir(parents=True)
    git(a, "init", "-q", "-b", "main")
    git(a, "config", "user.email", "a@b.c")
    git(a, "config", "user.name", "t")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", f"{home}/.local/bin:/usr/bin:/bin")
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    (a / "AGENTS.md").write_text("# mine\n")
    subprocess.run([sys.executable, "-m", "semipilot", "--repo", str(a), "init", "--harness", "claude"], check=True, capture_output=True, env=env)
    skill = a / ".claude/skills/semipilot/SKILL.md"
    skill.write_text(skill.read_text().replace(__version__, "0.9.1"))
    git(a, "add", "-A")
    git(a, "commit", "-qm", "project")
    monkeypatch.chdir(a)
    return home, a


def says_version(home):
    r = subprocess.run(["semipilot", "--version"], capture_output=True, text=True, cwd=home)
    return r.stdout.strip()


def test_first_time_then_again(up, place, capsys):
    home, a = place
    before = (a / "AGENTS.md").read_text()
    assert up.main(["--yes"]) == 0
    out = capsys.readouterr().out
    assert "0.9.1 -> " + __version__ in out and ".claude/skills/semipilot/SKILL.md" in out
    assert says_version(home) == f"semipilot {__version__}"
    assert (a / "AGENTS.md").read_text() == before
    assert git(a, "status", "--porcelain").split() == ["M", ".claude/skills/semipilot/SKILL.md"]
    git(a, "commit", "-qam", "update")
    assert up.main(["--yes"]) == 0
    assert "was up to date already" in capsys.readouterr().out and not git(a, "status", "--porcelain")


def test_a_newer_project_goes_to_the_version_of_the_folder_too(up, place):
    _, a = place
    skill = a / ".claude/skills/semipilot/SKILL.md"
    skill.write_text(skill.read_text().replace("0.9.1", "99.0"))
    git(a, "commit", "-qam", "newer")
    assert up.main([str(a), "--yes"]) == 0
    assert f'"{__version__}"' in skill.read_text()


def test_it_adds_no_knowledge_layer(up, place):
    _, a = place
    git(a, "rm", "-rqf", "docs/cards", "scripts/kb")
    (a / "AGENTS.md").write_text("# mine\n")
    git(a, "add", "-A")
    git(a, "commit", "-qm", "no knowledge layer")
    assert up.main(["--yes"]) == 0
    assert git(a, "status", "--porcelain").split() == ["M", ".claude/skills/semipilot/SKILL.md"]


def test_it_commits_only_its_own_files_after_a_yes(up, place, monkeypatch):
    _, a = place
    (a / "other.txt").write_text("mine")
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda q: "y")
    assert up.main([]) == 0
    assert git(a, "log", "-1", "--format=%s").strip() == f"chore: semiPilot {__version__}"
    assert git(a, "show", "--name-only", "--format=").split() == [".claude/skills/semipilot/SKILL.md"]
    assert git(a, "status", "--porcelain").split() == ["??", "other.txt"]


def test_the_copy_of_pipx_is_replaced(up, place):
    home, _ = place
    venv = home / "pipx/venvs/semipilot/bin"
    venv.mkdir(parents=True)
    (venv / "semipilot").write_text("#!/bin/sh\necho semipilot 0.9.3\n")
    (venv / "semipilot").chmod(0o755)
    shim = home / ".local/bin/semipilot"
    shim.symlink_to(venv / "semipilot")
    pipx = home / ".local/bin/pipx"
    pipx.write_text(f'#!/bin/sh\n[ "$1" = uninstall ] && rm "{shim}"\nexit 0\n')
    pipx.chmod(0o755)
    assert up.main(["--yes"]) == 0
    assert says_version(home) == f"semipilot {__version__}" and not shim.is_symlink()


def test_an_old_copy_that_cannot_be_removed_changes_nothing(up, place, capsys):
    home, a = place
    old = home / ".local/bin/semipilot"
    old.write_text("#!/nowhere/python\nprint('semipilot 0.9.3')\n")
    old.chmod(0o755)
    assert up.main(["--yes"]) == 1
    assert "could not be removed" in capsys.readouterr().out and "nowhere" in old.read_text()
    assert not git(a, "status", "--porcelain")


def test_a_folder_that_is_gone_is_named(up, place):
    home, _ = place
    up.main(["--yes"])
    f = home / ".local/bin/semipilot"
    f.write_text(f.read_text().replace(str(ROOT), "/gone/semiPilotPro-main"))
    r = subprocess.run(["semipilot", "status"], capture_output=True, text=True)
    assert r.returncode == 127 and "/gone/semiPilotPro-main is gone" in r.stderr


@pytest.mark.parametrize("why", ["stage", "dirty", "running", "none"])
def test_it_stops_before_it_changes_anything(up, place, capsys, monkeypatch, why):
    home, a = place
    if why == "stage":
        git(a, "checkout", "-qb", "stage/x")
    elif why == "dirty":
        (a / ".claude/skills/semipilot/SKILL.md").write_text("mine")
    elif why == "running":
        (a / ".semipilot/runs").mkdir(exist_ok=True)
        (a / ".semipilot/runs/stage.lock").write_text(str(os.getpid()))
    else:
        a = a.parent
        monkeypatch.chdir(a)
    assert up.main(["--yes"]) == 1
    said = {"stage": "a branch semiPilot builds on", "dirty": "not committed", "running": "is building", "none": "does not use semiPilot yet"}
    assert said[why] in capsys.readouterr().out and not (home / ".local/bin/semipilot").exists()


def test_from_inside_the_folder_it_finds_the_project_next_to_it(up, place, monkeypatch):
    _, a = place
    folder = a.parent / "semiPilotPro-main"
    folder.mkdir()
    monkeypatch.setattr(up, "HERE", folder)
    assert up.find_project(None, folder, None) == a
    b = a.parent / "projectB/.semipilot"
    b.mkdir(parents=True)
    (b / "config.yaml").write_text("")
    assert up.find_project(None, folder, lambda q: "2") == b.parent
    with pytest.raises(up.Stop):
        up.find_project(None, folder, lambda q: "")


def test_the_windows_launcher(up, monkeypatch):
    monkeypatch.setattr(up, "WINDOWS", True)
    text = up.launcher(Path("C:/Projects/semiPilotPro-main"))
    assert text.startswith("@echo off\r\n") and "-m semipilot %*" in text and up.MARK in text


def test_the_files_it_writes_are_new_to_git(up, place):
    """Same size, old date: git would not look inside."""
    import time
    _, a = place
    t0 = time.time() - 60
    assert up.main(["--yes"]) == 0
    assert (a / ".claude/skills/semipilot/SKILL.md").stat().st_mtime > t0


def test_a_project_from_before_0_9_8_gets_the_block_and_keeps_its_own_lines(up, place):
    _, a = place
    (a / ".gitattributes").write_text("*.png binary\n")
    git(a, "commit", "-qam", "as it was")
    assert up.main(["--yes"]) == 0
    text = (a / ".gitattributes").read_text()
    assert text.startswith("*.png binary\n") and "openspec/** linguist-generated" in text
    assert ".gitattributes" in git(a, "status", "--porcelain")


def test_your_uncommitted_gitattributes_stop_it(up, place, capsys):
    _, a = place
    (a / ".gitattributes").write_text("mine\n")
    assert up.main(["--yes"]) == 1 and ".gitattributes" in capsys.readouterr().out
