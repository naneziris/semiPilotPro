"""Two requests of one project at the same time: a second working copy next to the project.

    Projects/palaistra/      copy 1, the project itself
    Projects/palaistra-2/    copy 2, a git worktree semiPilot made; it is used again and again

Each copy has its own branch, files, `.semipilot/runs/` and worker, so one request can be worked out, asked about and approved
while another one is built. What they share is the repository and whatever runs on this computer, usually one test database that
every build resets. So **builds take turns** (`Turn`), and a request that changes the same files as one that is not merged yet
is built after that merge (`overlap`; the waiting is in stage.py).

Copies are found by reading git's own files: this is asked often, also for the status line.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Optional

from .config import Layout

MARK = "copy.json"
LOCK = "semipilot-build.json"
FILES = (".env", ".env.*", ".claude/settings.local.json")
INSTALL = (("pnpm-lock.yaml", "pnpm install --frozen-lockfile"), ("yarn.lock", "yarn install --frozen-lockfile"), ("bun.lock", "bun install"),
           ("bun.lockb", "bun install"), ("package-lock.json", "npm ci"), ("uv.lock", "uv sync"), ("poetry.lock", "poetry install"))


class CopyError(RuntimeError):
    pass


# ------------------------------------------------------------------------------- finding them
def _where(repo: Path) -> Optional[tuple[Path, Path, str]]:
    """(git's common folder, the top folder of this copy, the project's path inside it), or None without git."""
    repo = Path(repo).resolve()
    for top in (repo, *repo.parents):
        g = top / ".git"
        if g.is_dir():
            return g, top, os.path.relpath(repo, top)
        if g.is_file():
            try:
                own = (top / g.read_text(encoding="utf-8").partition("gitdir:")[2].strip()).resolve()
                common = (own / (own / "commondir").read_text(encoding="utf-8").strip()).resolve()
            except OSError:
                return None  # a submodule: a repository of its own, without copies
            return common, top, os.path.relpath(repo, top)
    return None


def all_(repo: Path) -> list[tuple[int, Path]]:
    """[(1, the project), (2, its second copy) …]. Only copies semiPilot made count, not other worktrees."""
    w = _where(repo)
    if not w or w[0].name != ".git":
        return [(1, Path(repo).resolve())]
    common, _, inside = w
    out = [(1, (common.parent / inside).resolve())]
    for f in sorted((common / "worktrees").glob("*/gitdir")):
        try:
            d = (Path(f.read_text(encoding="utf-8").strip()).parent / inside).resolve()
            n = int(json.loads((Layout(d).runs / MARK).read_text(encoding="utf-8"))["n"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        out.append((n, d))
    return sorted(out)


def number(repo: Path) -> int:
    here = Path(repo).resolve()
    return next((n for n, d in all_(repo) if d == here), 1)


def is_copy(repo: Path) -> bool:
    return number(repo) > 1


def main(repo: Path) -> Path:
    return all_(repo)[0][1]


def others(repo: Path) -> list[tuple[int, Path]]:
    here = Path(repo).resolve()
    return [(n, d) for n, d in all_(repo) if d != here]


def pick(repo: Path, n: Optional[int]) -> Path:
    """The folder of copy `n`; without a number the one you are in."""
    if not n:
        return Path(repo)
    found = dict(all_(repo))
    if n not in found:
        raise CopyError(f"there is no copy {n}. " + ("There is only the project itself." if len(found) == 1 else
                                                     f"There are: {', '.join(map(str, found))}."))
    return found[n]


def runs(repo: Path) -> list[Path]:
    """The `.semipilot/runs/` of every copy: what earlier builds took and cost counts wherever they ran."""
    return [Layout(d).runs for _, d in all_(repo)]


def settings(cfg: dict) -> dict:
    return cfg.get("copies") or {}


# ------------------------------------------------------------------------------- making one
def _git(cwd: Path, *args: str) -> tuple[int, str]:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def _lock_of(d: Path) -> tuple[str, str]:
    """(the command that installs the project's packages, a fingerprint of its lockfile)."""
    for name, cmd in INSTALL:
        if (d / name).is_file():
            return cmd, hashlib.sha256((d / name).read_bytes()).hexdigest()
    return "", ""


def make(repo: Path, cfg: dict, free: Callable[[Path], bool]) -> tuple[int, Path]:
    """A copy nobody works in: an existing one, or a new one. Fast; `prepare` does what takes time."""
    if cfg.get("private") or (cfg.get("git") or {}).get("local_paths"):
        raise CopyError("a second copy does not work in private mode: the specs are not in git, so the copy would not have them")
    w = _where(repo)
    if not w or w[0].name != ".git":
        raise CopyError("a second copy needs a normal git repository")
    there, most = dict(all_(repo)), int(settings(cfg).get("max") or 1)
    for n in range(2, most + 1):
        if n in there and free(there[n]):
            return n, there[n]
    n = next((n for n in range(2, most + 1) if n not in there), 0)
    if not n:
        raise CopyError(f"every copy is in use ({most}, `copies.max` in .semipilot/config.yaml). Finish or merge one of these requests first"
                        if most > 1 else "second copies are switched off (`copies.max` in .semipilot/config.yaml)")
    common, _, inside = w
    top = common.parent
    to = top.parent / f"{top.name}-{n}"
    if to.exists():
        raise CopyError(f"{to} exists and is not a copy semiPilot made. Move it away, or work in it yourself")
    _git(top, "worktree", "prune")
    code, out = _git(top, "worktree", "add", "-q", "--detach", str(to), "HEAD")
    if code:
        raise CopyError(f"git could not make the second copy: {out}")
    d = (to / inside).resolve()
    if not (d / ".semipilot" / "config.yaml").is_file():
        _git(top, "worktree", "remove", "--force", str(to))
        raise CopyError(".semipilot/config.yaml is not committed, so a second copy would not have it. Commit it first")
    _mark(d, {"n": n})
    return n, d


def _mark(d: Path, data: dict) -> None:
    f = Layout(d).runs / MARK
    f.parent.mkdir(parents=True, exist_ok=True)
    try:
        old = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    f.write_text(json.dumps({**old, **data}) + "\n", encoding="utf-8")


def prepare(d: Path, cfg: dict, say: Callable) -> None:
    """What git does not bring: your local settings and the installed packages. Again only when the lockfile changed."""
    home = main(d)
    if home == Path(d).resolve():
        return
    for pattern in settings(cfg).get("files") or FILES:
        for f in home.glob(pattern):
            rel = f.relative_to(home)
            if f.is_file() and not f.name.endswith((".bak", ".example")) and _git(home, "check-ignore", "-q", str(rel))[0] == 0:
                (d / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, d / rel)
    try:
        known = json.loads((Layout(d).runs / MARK).read_text(encoding="utf-8")).get("installed")
    except (OSError, ValueError):
        known = None
    own, (cmd, now) = settings(cfg).get("setup"), _lock_of(d)
    now = now or "none"
    if known == now or not (own or cmd):
        return
    say("Preparing the second copy (only this time, or when packages changed)…")
    done = False
    mods = home / "node_modules"
    if not own and mods.is_dir() and not (d / "node_modules").exists() and _lock_of(home)[1] == now:
        flags = ["-Rc"] if sys.platform == "darwin" else ["-R", "--reflink=auto"]  # a clone takes no space on a Mac
        done = os.name != "nt" and subprocess.run(["cp", *flags, str(mods), str(d / "node_modules")], capture_output=True).returncode == 0
        if not done:
            shutil.rmtree(d / "node_modules", ignore_errors=True)
    if not done:
        r = subprocess.run(own or cmd, shell=True, cwd=d, capture_output=True, text=True)
        if r.returncode:
            raise CopyError(f"`{own or cmd}` failed in the second copy ({d}):\n" + "\n".join((r.stdout + r.stderr).strip().splitlines()[-8:]))
    _mark(d, {"installed": now})


def remove(d: Path) -> None:
    """Take a copy away. What its builds took and cost moves to the project."""
    home = main(d)
    if home == Path(d).resolve():
        raise CopyError("that is the project itself")
    if _git(d, "status", "--porcelain")[1]:
        raise CopyError(f"{d} has changes that are not committed")
    for f in Layout(d).runs.iterdir() if Layout(d).runs.is_dir() else []:
        to = Layout(home).runs / f.name
        if f.name not in (MARK, "chat", "stage.lock") and not to.exists():
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(to))
    top = _where(d)[1]
    code, out = _git(home, "worktree", "remove", "--force", str(top))
    if code:
        raise CopyError(f"git could not remove {top}: {out}")


# ------------------------------------------------------------------------------- one build at a time
_mine = 0


def _busy(data: dict) -> bool:
    from .chat import _is_worker
    return bool(data.get("pid")) and int(data["pid"]) != os.getpid() and _is_worker(str(data["pid"]))


def _lock_file(repo: Path) -> Optional[Path]:
    w = _where(repo)
    return w[0] / LOCK if w and w[0].is_dir() else None


def _read(f: Path) -> dict:
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def building(repo: Path) -> dict:
    """Who has the turn right now, if it is another process: {"title", "folder"}."""
    f = _lock_file(repo)
    d = _read(f) if f else {}
    return d if d and _busy(d) else {}


def _take(f: Path, data: dict) -> bool:
    tmp = f.with_name(f"{f.name}.{os.getpid()}")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    try:
        try:
            os.link(tmp, f)  # complete or not there: nobody reads half a file
            return True
        except FileExistsError:
            pass
        except OSError:  # a file system without hard links
            try:
                with open(f, "x", encoding="utf-8") as out:
                    out.write(json.dumps(data))
                return True
            except FileExistsError:
                pass
        if _busy(_read(f)):
            return False
        old = f.with_name(f"{f.name}.old.{os.getpid()}")  # left by a process that is gone
        try:
            os.rename(f, old)
        except OSError:
            return False
        if _busy(_read(old)) and not f.exists():  # somebody took it in between: it is theirs
            os.rename(old, f)
        else:
            old.unlink(missing_ok=True)
        return False
    finally:
        tmp.unlink(missing_ok=True)


@contextlib.contextmanager
def turn(repo: Path, title: str = "", waiting: Callable[[dict], None] = lambda _: None, sleep: Callable = time.sleep):
    """Builds and checks of all copies, one after another. Inside itself it does nothing. A process that ended lost its turn."""
    global _mine
    f = _lock_file(repo)
    if _mine or f is None:
        yield
        return
    told = False
    while not _take(f, {"pid": os.getpid(), "title": title, "folder": str(repo)}):
        who = building(repo)
        if who and not told:
            waiting(who)
            told = True
        sleep(2 if who else 0.05)
    _mine = 1
    try:
        yield
    finally:
        _mine = 0
        f.unlink(missing_ok=True)
