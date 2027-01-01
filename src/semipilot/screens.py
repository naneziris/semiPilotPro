"""Pictures of the finished screens, next to the pictures of how they should look.

Tests prove what a screen does, not that it looks right: on the first real project four changes passed every check and did not
look like the design. So the project names a command that takes pictures of its screens (`screens.command`, for example a
Playwright script). It runs once when a request is ready, and writes `<name>.png` into the folder in SEMIPILOT_SCREENS. A picture
with the same name in `screens.references` is shown next to it. A person compares them: nothing here decides, and no failure
here stops a request.
"""
from __future__ import annotations

import fnmatch
import html
import os
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import quote

from .activity import Activity

PICTURES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg")
LOOKS = PICTURES + (".html", ".htm")


def settings(cfg: dict) -> dict:
    return cfg.get("screens") or {}


def references(repo: Path, cfg: dict) -> list[str]:
    """The pictures (and pages) of how screens should look, relative to the repository."""
    at = str(settings(cfg).get("references") or "")
    folder = Path(repo) / at
    if not at or not folder.is_dir():
        return []
    return sorted(f.relative_to(repo).as_posix() for f in folder.rglob("*") if f.is_file() and f.suffix.lower() in LOOKS)


def words(repo: Path, cfg: dict) -> str:
    """For the agents that write the specs and the code. '' without pictures."""
    found = references(repo, cfg)
    if not found:
        return ""
    shown = ", ".join(f"`{f}`" for f in found[:12]) + (f" and {len(found) - 12} more in `{settings(cfg)['references']}`" if len(found) > 12 else "")
    return (f"How screens should look: {shown}. When the work touches one of these screens, open its picture (or page) before you write, and "
            "follow it: what is on the screen, in which order, sizes, spacing, colours. Where the picture and the approved specs differ, "
            "the specs count; say so.")


def wanted(cfg: dict, changed: list[str]) -> bool:
    """Is there a command, and did anything change that people see?"""
    s = settings(cfg)
    return bool(s.get("command")) and any(fnmatch.fnmatch(f, p) or fnmatch.fnmatch(f, p.replace("**/", "")) for f in changed for p in s.get("when") or ["*"])


def take(repo: Path, cfg: dict, out: Path) -> tuple[list[dict], str]:
    """Run the project's command. ([{"name", "picture", "reference"}], what went wrong). Paths are relative to the repository."""
    repo, s = Path(repo), settings(cfg)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)
    limit, problem = float(s.get("timeout_seconds") or 300), ""
    with Activity("taking pictures of the screens", limit), tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as said:
        try:  # into a file and not a pipe: a server the command left running would keep a pipe open
            p = subprocess.Popen(str(s["command"]), shell=True, cwd=repo, env={**os.environ, "SEMIPILOT_SCREENS": str(out.resolve())},
                                 stdin=subprocess.DEVNULL, stdout=said, stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as e:
            return [], str(e)
        try:
            if p.wait(timeout=limit):
                said.seek(0)
                problem = f"`{s['command']}` failed: " + " ".join(said.read().strip().splitlines()[-2:])[:300]
        except subprocess.TimeoutExpired:
            problem = f"`{s['command']}` took longer than {int(limit)} seconds"
        finally:
            try:  # the command, and a server or a browser it may have left behind
                os.killpg(p.pid, signal.SIGKILL)
            except (OSError, AttributeError):
                pass
            p.wait()
    like = {}
    for f in references(repo, cfg):
        like.setdefault(Path(f).stem.lower(), []).append(f)
    found = []
    for f in sorted(x for x in out.rglob("*") if x.suffix.lower() in PICTURES):
        refs = sorted(like.get(f.stem.lower(), []), key=lambda r: not r.lower().endswith(PICTURES))  # a picture before a page
        found.append({"name": f.stem, "picture": f.relative_to(repo).as_posix(), "reference": refs[0] if refs else ""})
    if not found and not problem:
        problem = f"`{s['command']}` wrote no picture into the folder in SEMIPILOT_SCREENS"
    return found, problem


def page(repo: Path, out: Path, title: str, shots: list[dict]) -> str:
    """One page with every screen next to its reference. Returns its path, relative to the repository."""
    def src(rel: str) -> str:
        return html.escape(quote(Path(os.path.relpath(Path(repo) / rel, out)).as_posix()), quote=True)
    L = ["<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>", f"<title>{html.escape(title)}</title>",
         "<style>body{font:16px system-ui;margin:24px;background:#f4f4f2;color:#222}section{margin:0 0 40px}"
         ".two{display:flex;gap:24px;align-items:flex-start;flex-wrap:wrap}figure{margin:0;flex:1 1 320px;max-width:640px}"
         "figcaption{margin:0 0 8px;color:#555}img,iframe{width:100%;border:1px solid #ccc;background:#fff}iframe{height:900px}</style>",
         f"<h1>{html.escape(title)}</h1>"]
    for x in shots:
        ref = x["reference"]
        L.append(f"<section><h2>{html.escape(x['name'])}</h2><div class=two><figure><figcaption>Built</figcaption><img src=\"{src(x['picture'])}\"></figure>")
        if ref:
            tag = f'<img src="{src(ref)}">' if ref.lower().endswith(PICTURES) else f'<iframe src="{src(ref)}"></iframe>'
            L.append(f"<figure><figcaption>How it should look</figcaption>{tag}</figure>")
        L.append("</div></section>")
    f = Path(out) / "compare.html"
    f.write_text("\n".join(L) + "\n", encoding="utf-8")
    return f.relative_to(repo).as_posix()
