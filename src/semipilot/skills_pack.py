"""The semiPilot skill pack: where the skills live, and copying them into a project for a harness.

Skills are plain Agent Skills folders (`<name>/SKILL.md` + `references/`, `examples/`, `scripts/`, `assets/`). They
are the single source of truth for everything an agent does interactively and for the knowledge-layer tooling
(`semipilot-knowledge/scripts/kb.py`, `semipilot-knowledge/assets/templates/`).

Lookup order: the copy packaged inside the installed wheel (`semipilot/skills`), then the repository's top-level
`skills/` folder (running from a checkout or a download with `bin/semipilot`).
"""
from __future__ import annotations

import re
import shutil
from importlib import resources
from pathlib import Path
from typing import Optional

SKILLS = ("semipilot", "semipilot-spec-critic", "semipilot-knowledge", "semipilot-review")
RETIRED = ("semipilot-refine", "semipilot-run", "semipilot-scribe")  # installed by versions before 0.7

# Project-level skill folders each harness's chat reads (and the CLI where it differs).
#   GitHub Copilot — VS Code chat (Copilot harness) and Copilot CLI both read `.agents/skills/` (also `.github/skills/`);
#   Claude Code    — reads `.claude/skills/` only.
SKILL_DIRS = {"copilot": ".agents/skills", "claude": ".claude/skills"}
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "Thumbs.db")


def skills_root() -> Path:
    try:
        packaged = Path(str(resources.files("semipilot").joinpath("skills")))
        if (packaged / "semipilot" / "SKILL.md").exists():
            return packaged
    except (ModuleNotFoundError, TypeError):  # pragma: no cover
        pass
    checkout = Path(__file__).resolve().parents[2] / "skills"
    if (checkout / "semipilot" / "SKILL.md").exists():
        return checkout
    raise FileNotFoundError("semipilot's skills/ folder is missing — reinstall, or keep the downloaded folder whole")


def skill_path(name: str) -> Path:
    return skills_root() / name


def kb_script() -> Path:
    return skill_path("semipilot-knowledge") / "scripts" / "kb.py"


def template(name: str) -> str:
    return (skill_path("semipilot-knowledge") / "assets" / "templates" / name).read_text(encoding="utf-8")


def skill_version(skill_dir: Path) -> str:
    """`metadata.version` from a SKILL.md frontmatter ('' when absent or unreadable)."""
    try:
        text = (Path(skill_dir) / "SKILL.md").read_text(encoding="utf-8")
    except OSError:
        return ""
    m = re.search(r'^\s+version:\s*"?([^"\n]+)"?\s*$', text.split("\n---", 2)[0] if text.startswith("---") else "", re.MULTILINE)
    return m.group(1).strip() if m else ""


def _newer(a: str, b: str) -> bool:
    """True when version a is newer than b (numeric dotted versions; anything unparsable is not newer)."""
    def key(v):
        try:
            return tuple(int(x) for x in v.split("."))
        except ValueError:
            return None
    ka, kb = key(a), key(b)
    return bool(ka and kb and ka > kb)


def outdated(project: Path) -> str:
    """One sentence when a skill in the project is from another version than this semipilot, "" when all is well. An old skill
    sends the chat through steps that no longer exist, and nothing else would show it."""
    from . import __version__
    for harness, d in SKILL_DIRS.items():
        for name in SKILLS:
            v = skill_version(Path(project) / d / name)
            if _newer(__version__, v):
                return (f"The semiPilot skills in this project ({d}/) are from {v}, semipilot is {__version__}: the chat may suggest steps "
                        f"that are out of date. On your main branch: `semipilot init --harness {harness}`, commit, start the chat again.")
            if _newer(v, __version__):
                return (f"The semiPilot skills in this project ({d}/) are from {v}, but semipilot on this computer is {__version__}: update "
                        "semipilot.")
    return ""


def install_skills(project: Path, harness: str, force: bool = False, names: Optional[tuple] = None) -> list:
    """Copy the skills into the harness's project skill folder. Returns [(action, path)].

    semipilot owns the `semipilot-*` folders: an installed copy from another semipilot version is replaced (that is
    how an upgrade reaches the project), and `force` replaces it regardless. A copy of the current version is kept.
    Customise a skill by copying it under your own name, not by editing these folders."""
    dest_root = Path(project) / SKILL_DIRS[harness]
    report = []
    for name in names or SKILLS:
        dest = dest_root / name
        src = skill_path(name)
        installed, packaged = skill_version(dest), skill_version(src)
        if dest.exists() and not force and (installed == packaged or _newer(installed, packaged)):
            report.append(("skip", dest))  # current, or newer than this semipilot (never downgrade silently)
            continue
        action = "update" if dest.exists() else "write"
        if dest.exists():
            shutil.rmtree(dest)
        # `copy`, not `copy2`: with the old file date git can miss a file that changed and kept its size (0.9.5 -> 0.9.6)
        shutil.copytree(src, dest, ignore=IGNORE, copy_function=shutil.copy)
        report.append((action, dest))
    for name in RETIRED if names is None else ():
        if (dest_root / name / "SKILL.md").exists():
            shutil.rmtree(dest_root / name)
            report.append(("remove", dest_root / name))
    return report
