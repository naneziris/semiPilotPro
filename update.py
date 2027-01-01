#!/usr/bin/env python3
"""Update semiPilot, and one project, to the version in this folder. Needs no network, no pip and no pipx.

Put this folder (GitHub: Code -> Download ZIP, unzipped) next to your project, then, in the project:

    python3 ../semiPilotPro-main/update.py            Windows:  py ..\\semiPilotPro-main\\update.py

It makes the `semipilot` command start from this folder, and brings the project's skills, hooks and OpenSpec schema to the same
version. Your config, AGENTS.md and code stay as they are. It says what it will do and asks first (`--yes`: do not ask).
"""
from __future__ import annotations

import argparse
import os
import shlex
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Optional

HERE = Path(__file__).resolve().parent
MARK = "semipilot-launcher"
WINDOWS = os.name == "nt"

if sys.version_info < (3, 9):
    sys.exit("semiPilot needs Python 3.9 or newer; this is " + sys.version.split()[0])
sys.path.insert(0, str(HERE / "src"))
sys.dont_write_bytecode = True


class Stop(Exception):
    """Nothing was changed; the text says why and what to do."""


def git(project: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=project, capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


def is_project(d: Path) -> bool:
    return (d / ".semipilot" / "config.yaml").is_file()


# ------------------------------------------------------------------------------- which project
def find_project(given: Optional[str], cwd: Path, ask) -> Path:
    if given:
        d = Path(given).expanduser().resolve()
        if not is_project(d):
            raise Stop(f"{d} does not use semiPilot yet (no .semipilot/config.yaml). To set it up, in that folder:\n"
                       f"  {command_line(HERE)} init --harness claude      (or copilot)")
        return d
    if HERE != cwd and HERE not in cwd.parents:
        for d in (cwd, *cwd.parents):
            if is_project(d):
                return d
            if (d / ".git").exists():
                break
        return find_project(str(cwd), cwd, ask)
    near = sorted((d for d in HERE.parent.iterdir() if d.is_dir() and d != HERE and is_project(d)
                   and not (d / ".semipilot" / "runs" / "copy.json").exists()), key=lambda d: d.name.lower())
    if not near:
        raise Stop(f"No project with semiPilot next to this folder (in {HERE.parent}).\nMove this folder next to your project, or name the "
                   "project: update.py <path>")
    if len(near) == 1:
        return near[0]
    print("Which project?")
    for i, d in enumerate(near, 1):
        print(f"  {i}. {d.name}")
    a = ask("Number: ").strip()
    if not a.isdigit() or not 1 <= int(a) <= len(near):
        raise Stop("No project chosen.")
    return near[int(a) - 1]


def check_project(project: Path) -> None:
    """It must be safe to change the project now."""
    from semipilot import copies
    from semipilot.chat import alive
    from semipilot.stage import _alive
    if copies.is_copy(project):
        raise Stop(f"{project} is a second copy semiPilot made. Run this in the project itself: {copies.main(project)}")
    for n, d in copies.all_(project):  # every copy uses the same `semipilot` command
        lock = d / ".semipilot" / "runs" / "stage.lock"
        if alive(d) or (lock.exists() and _alive(lock.read_text().strip())):
            raise Stop("semiPilot is building in this project" + (f" (copy {n}, {d})" if n > 1 else "") + ". Let it finish, or stop it, then run this again.")
    if not git(project, "rev-parse", "--git-dir"):
        raise Stop(f"{project} is not a git repository.")
    branch = git(project, "branch", "--show-current").strip()
    if branch.startswith(("stage/", "semipilot/")):
        raise Stop(f"{project.name} is on {branch}, a branch semiPilot builds on. Switch to your main branch, then run this again.")
    mine = [".claude/skills/semipilot*", ".agents/skills/semipilot*", "openspec/schemas/semipilot", ".claude/hooks", ".gitattributes"]
    dirty = git(project, "status", "--porcelain", "--", *mine)
    if dirty.strip():
        raise Stop("semiPilot changes these files, and they have changes of yours that are not committed:\n" + dirty.rstrip()
                   + "\nCommit or undo them, then run this again.")


# ------------------------------------------------------------------------------- the `semipilot` command
def python() -> str:
    """An interpreter that stays: not the one of a virtual environment."""
    return getattr(sys, "_base_executable", None) or sys.executable


def command_line(folder: Path) -> str:
    return str(folder / "bin" / ("semipilot.cmd" if WINDOWS else "semipilot"))


def launcher(folder: Path) -> str:
    if WINDOWS:
        return "\r\n".join(["@echo off", f"rem {MARK}: starts semiPilot from the folder below. update.py writes this file.",
                            f'set "SEMIPILOT_HOME={folder}"',
                            'if not exist "%SEMIPILOT_HOME%\\src\\semipilot\\__init__.py" (echo semipilot: the folder %SEMIPILOT_HOME% is gone. '
                            "Put it back, or run update.py of a newer one. 1>&2 & exit /b 127)",
                            'if defined PYTHONPATH (set "PYTHONPATH=%SEMIPILOT_HOME%\\src;%PYTHONPATH%") else (set "PYTHONPATH=%SEMIPILOT_HOME%\\src")',
                            f'"{python()}" -m semipilot %*', ""])
    return f"""#!/bin/sh
# {MARK}: starts semiPilot from the folder below. update.py writes this file.
home={shlex.quote(str(folder))}
python={shlex.quote(python())}
[ -f "$home/src/semipilot/__init__.py" ] || {{
  echo "semipilot: the folder $home is gone. Put it back, or run update.py of a newer one." >&2; exit 127; }}
[ -x "$python" ] || python=python3
PYTHONPATH="$home/src${{PYTHONPATH:+:$PYTHONPATH}}" exec "${{PYTHON:-$python}}" -m semipilot "$@"
"""


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def current_command() -> tuple[str, Optional[Path]]:
    """How `semipilot` starts now: (none | launcher | folder | pipx | pip, the file on the PATH)."""
    found = shutil.which("semipilot")
    if not found:
        return "none", None
    path = Path(found)
    if MARK in read(path):
        return "launcher", path
    if (path.resolve().parent.parent / "src" / "semipilot" / "__init__.py").is_file():
        return "folder", path
    return ("pipx" if "pipx" in str(path.resolve()).lower() or _pipx_has_it() else "pip"), path


def _pipx_has_it() -> bool:
    if not shutil.which("pipx"):
        return False
    r = subprocess.run(["pipx", "list", "--short"], capture_output=True, text=True)
    return any(line.split()[:1] == ["semipilot"] for line in r.stdout.splitlines())


def version_of(path: Optional[Path]) -> str:
    if not path:
        return ""
    try:
        r = subprocess.run([str(path), "--version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.split()[-1] if r.returncode == 0 and r.stdout.split() else ""


def set_command(kind: str, path: Optional[Path]) -> Path:
    """`semipilot` starts from this folder. Returns the launcher."""
    if kind == "folder" and path.resolve().parent.parent == HERE:
        return path
    if kind in ("pipx", "pip"):
        if kind == "pipx":
            cmd = ["pipx", "uninstall", "semipilot"]
        else:
            first = read(path).splitlines()[:1]  # `#!/path/to/python`: the one it was installed with
            owner = first[0][2:].strip() if first and first[0].startswith("#!") and "python" in first[0] else python()
            cmd = [owner, "-m", "pip", "uninstall", "-y", "semipilot"]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True)
            failed = r.returncode != 0 or path.exists()
            why = (r.stderr or r.stdout).strip()[-300:]
        except OSError as e:
            failed, why = True, str(e)
        if failed:
            raise Stop(f"The old semipilot ({path}) could not be removed: {why}\nRemove it yourself (`{' '.join(cmd)}`), then run this again.")
    folder = path.parent if path and kind != "folder" else Path.home() / ".local" / "bin"
    target = folder / ("semipilot.cmd" if WINDOWS else "semipilot")
    folder.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        target.unlink()
    target.write_text(launcher(HERE), encoding="utf-8", newline="")
    if not WINDOWS:
        target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return target


# ------------------------------------------------------------------------------- the project
def project_version(project: Path) -> tuple[str, list[str]]:
    from semipilot.skills_pack import SKILL_DIRS, skill_version
    found = {h: skill_version(project / d / "semipilot") for h, d in SKILL_DIRS.items() if (project / d / "semipilot" / "SKILL.md").is_file()}
    return next(iter(found.values()), ""), list(found)


def status(project: Path) -> set[str]:
    out = subprocess.run(["git", "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all", "--", "."], cwd=project,
                         capture_output=True, text=True).stdout
    return {x[3:] for x in out.split("\0") if len(x) > 3}


def update_project(project: Path, chats: list[str]) -> list[str]:
    """`semipilot init` of this version. Returns the files it changed, from the repository's root."""
    before = status(project)
    env = {**os.environ, "PYTHONPATH": str(HERE / "src") + os.pathsep + os.environ.get("PYTHONPATH", "")}
    from semipilot.config import knowledge_layer_present
    skills = ["--skills", "both" if len(chats) > 1 else chats[0]] if chats else []
    if not knowledge_layer_present(project, {}):  # an update brings nothing the project did not have
        skills.append("--no-knowledge")
    r = subprocess.run([sys.executable, "-m", "semipilot", "--repo", str(project), "init", "--force", *skills], cwd=project, env=env,
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"`semipilot init` failed:\n{(r.stdout + r.stderr).strip()[-1500:]}")
    return sorted(status(project) - before)


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description="Update semiPilot, and one project, to the version in this folder.")
    ap.add_argument("project", nargs="?", help="the project's folder (default: the one you are in, or one next to this folder)")
    ap.add_argument("--yes", "-y", action="store_true", help="do not ask; commits nothing")
    a = ap.parse_args(argv)

    def ask(prompt: str) -> str:
        if not sys.stdin.isatty():
            raise Stop("It needs an answer, and nobody is there to type it. Name the project and add --yes.")
        return input(prompt)

    try:
        from semipilot import __version__ as new
        project = find_project(a.project, Path.cwd().resolve(), ask)
        check_project(project)
        kind, path = current_command()
        was, chats = project_version(project)
        old = version_of(path)
        same = kind == "folder" and path.resolve().parent.parent == HERE
        print(f"semiPilot {new}, from {HERE}\n")
        print(f"  1. The command `semipilot` ({old or 'not there yet'}) will start from this folder" + (": it does already." if same else "."))
        if kind in ("pipx", "pip"):
            print(f"     The copy installed with {kind} is removed first.")
        print(f"  2. {project.name}: skills, hooks and OpenSpec schema {was or '?'} -> {new}. Config, AGENTS.md and code stay.\n")
        if not a.yes and ask("Go on? [Y/n] ").strip().lower() not in ("", "y", "yes"):
            print("Nothing was changed.")
            return 3
        target = set_command(kind, path)
        print(f"\n[ok] semipilot {version_of(target) or new}  ({target})")
        files = update_project(project, chats)
    except Stop as e:
        print(f"\n{e}")
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.")
        return 2
    except RuntimeError as e:
        print(f"\n{e}")
        return 2
    print(f"[ok] {project.name}: " + (f"{len(files)} files updated" if files else "was up to date already"))
    for f in files:
        print(f"       {f}")
    if files:
        message = f"chore: semiPilot {new}"
        branch = git(project, "branch", "--show-current").strip()
        if not a.yes and ask(f"\nCommit these files on {branch}? [Y/n] ").strip().lower() in ("", "y", "yes"):
            top = Path(git(project, "rev-parse", "--show-toplevel").strip())
            for cmd in (["git", "add", "--", *files], ["git", "commit", "-q", "-m", message, "--", *files]):
                r = subprocess.run(cmd, cwd=top, capture_output=True, text=True)
                if r.returncode != 0:
                    print(f"Not committed: {(r.stderr or r.stdout).strip()[-400:]}")
                    return 2
            print(f"[ok] committed: {message}")
        else:
            print(f'\nCommit them:  git add -A && git commit -m "{message}"')
    found = shutil.which("semipilot")
    if not found:
        print(f"\nOne thing left: {target.parent} is not on your PATH. "
              + ("Add it under Environment Variables, Path." if WINDOWS else
                 f"Run this once, then open a new terminal:\n  echo 'export PATH=\"{target.parent}:$PATH\"' >> ~/.zshrc"))
    elif Path(found).resolve() != target.resolve():
        print(f"\nOne thing left: your PATH finds another semipilot first: {found}. Remove that folder from your PATH.")
    if not shutil.which("openspec"):
        print("\nOpenSpec is not on your PATH, and semiPilot needs it. It is in the offline package (offline/INSTALL-OFFLINE.md).")
    print(f"\nKeep {HERE} where it is: semipilot starts from there. Now start Claude Code or Copilot again.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
