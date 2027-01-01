"""How much of a change a person has to read. A request of 12,000 lines says nothing: most of it can be tests, specs and a
lockfile, or it can be code nobody will really review. So lines are counted by kind, and only code counts for the limit."""
from __future__ import annotations

import fnmatch
import json
import subprocess
from pathlib import Path
from typing import Optional

KINDS = {"tests": "tests", "docs": "specs and notes", "generated": "generated files"}
OWN = ("openspec/", ".semipilot/", "docs/cards/", "scripts/kb/", ".claude/", ".agents/", "harness-evals/")

BEGIN = "# semiPilot: nobody reads these line by line, so a request shows them collapsed (begin)"
END = "# semiPilot (end)"
COLLAPSED = ["openspec/**", ".semipilot/**", "harness-evals/**", "docs/cards/manifest.json", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock",
             "pnpm-lock.yaml", "bun.lock", "bun.lockb", "poetry.lock", "uv.lock", "Pipfile.lock", "Cargo.lock", "composer.lock", "Gemfile.lock",
             "go.sum", "*.snap"]


def _match(path: str, patterns: list) -> bool:
    return any(fnmatch.fnmatch(path, p) or fnmatch.fnmatch(path, p.replace("**/", "")) for p in patterns)


def _git(repo: Path, *args: str, stdin: Optional[str] = None) -> str:
    r = subprocess.run(["git", *args], cwd=repo, input=stdin, capture_output=True, text=True, errors="replace")
    return r.stdout if r.returncode == 0 else ""


def _marked_generated(repo: Path, files: list[str]) -> set[str]:
    """What the project's own .gitattributes calls generated."""
    out = _git(repo, "check-attr", "-z", "--stdin", "linguist-generated", "gitlab-generated", stdin="\0".join(files) + "\0").split("\0")
    return {out[i] for i in range(0, len(out) - 2, 3) if out[i + 2] in ("set", "true")}


def measure(repo: Path, a: str, b: str, cfg: dict) -> dict:
    """Changed lines (added and removed) from commit a to b: {read, files, tests, docs, generated, largest}."""
    parts, rows, i = _git(repo, "diff", "--numstat", "-z", "-M", "--relative", a, b).split("\0"), [], 0
    while i < len(parts):
        cols = parts[i].split("\t")
        i += 1
        if len(cols) < 3:
            continue
        path = cols[2]
        if not path:  # a rename: the old and the new path follow
            path, i = parts[i + 1], i + 2
        rows.append((path, sum(int(n) for n in cols[:2] if n.isdigit())))
    marked = _marked_generated(repo, [p for p, _ in rows]) if rows else set()
    tests, generated = (cfg.get("tests") or {}).get("patterns") or [], (cfg.get("size") or {}).get("generated") or []
    out, code = {"read": 0, "files": 0, "tests": 0, "docs": 0, "generated": 0}, []
    for path, n in rows:
        if path.startswith(OWN) or path.endswith((".md", ".mdx")):
            out["docs"] += n
        elif _match(path, generated) or path in marked:
            out["generated"] += n
        elif _match(path, tests):
            out["tests"] += n
        else:
            out["read"] += n
            out["files"] += 1
            code.append((n, path))
    out["largest"] = [p for _, p in sorted(code, reverse=True)[:5]]
    return out


def limit(cfg: dict) -> int:
    return int((cfg.get("size") or {}).get("max_lines") or 0)


def sentence(m: dict) -> str:
    rest = [f"{m[k]:,} of {word}" for k, word in KINDS.items() if m.get(k)]
    return (f"{m['read']:,} lines of code to read, in {m['files']} file{'s' if m['files'] != 1 else ''}."
            + (f" Not line by line: {', '.join(rest)}." if rest else ""))


def over(m: dict, cfg: dict) -> str:
    """What to do when it became more than a person reviews well, "" when it did not."""
    if not limit(cfg) or m["read"] <= limit(cfg):
        return ""
    return (f"That is more than the {limit(cfg):,} a person reviews well. Read it commit by commit, the largest files first: "
            + ", ".join(f"`{p}`" for p in m["largest"]))


def _built(repo: Path, fix: Optional[bool] = None) -> list[dict]:
    """The changes that were built and measured in this project. `fix`: of that kind only, or all as long as there is none."""
    seen = []
    for f in Path(repo).glob(".semipilot/stages/*/stage.json"):
        try:
            changes = json.loads(f.read_text(encoding="utf-8")).get("changes") or []
        except (OSError, ValueError, AttributeError):
            continue
        seen += [c for c in changes if c.get("status") == "done" and c.get("tasks") and c.get("size")]
    return seen if fix is None else [c for c in seen if (c.get("kind") == "fix") == fix] or seen


def lines_per_task(repo: Path, fix: bool = False) -> Optional[float]:
    """What a task of tasks.md came to in this project so far. A task of a fix is a fraction of one of a feature, so each is
    compared with its own kind, and with everything as long as there is none."""
    seen = _built(repo, fix)
    return sum(c["size"]["read"] for c in seen) / sum(c["tasks"] for c in seen) if seen else None


def tests_per_line(repo: Path, fix: bool = False) -> float:
    """Lines of tests per line of code here; 2 as long as nothing is known."""
    seen = [c["size"] for c in _built(repo, fix) if "tests" in c["size"]]
    code = sum(m["read"] for m in seen)
    return sum(m["tests"] for m in seen) / code if code else 2.0


def _round(n: float) -> int:
    return int(round(n, -1 if n < 100 else -2))


def expected(repo: Path, tasks: int, lines: int, text: int, specs: int, fix: bool = False) -> str:
    """What the whole request will come to, said before the approval. `lines`: the scoper's own guess, used until something was
    built here. `text`, `specs`: what is written already; the specs arrive twice, in the archive and in openspec/specs."""
    per = lines_per_task(repo, fix)
    code = per * tasks if per and tasks else lines
    if not code:
        return ""
    code, tests, notes = _round(code), _round(code * tests_per_line(repo, fix)), _round(text + 2 * specs + 100)
    return (f"The request will be about {code + tests + notes:,} changed lines: {code:,} of code to read, {tests:,} of tests, "
            f"{notes:,} of specs and notes.")


def text_lines(text: str) -> int:
    """Lines as a person sees them: a line of 600 characters is five."""
    return sum(-(-len(l) // 120) for l in text.splitlines() if l.strip())


def max_text(cfg: dict, small: bool) -> int:
    most = int((cfg.get("size") or {}).get("max_text") or 0)
    return round(most * 0.6) if small else most


def split_first(repo: Path, cfg: dict, tasks: int, fix: bool = False) -> Optional[tuple[str, int]]:
    """(Why a change that is written down has to become smaller before it is built, the tasks it may keep), or None when it is
    fine. Tasks are a rough measure, so it takes clearly too many."""
    most, per = int((cfg.get("size") or {}).get("max_tasks") or 0), lines_per_task(repo, fix)
    lines = round(per * tasks) if per else 0
    if tasks < 2 or not (most and tasks > most or limit(cfg) and lines > 1.5 * limit(cfg)):
        return None
    keep = min(tasks - 1, most or tasks, int(limit(cfg) / per) if per and limit(cfg) else tasks)
    return f"{tasks} tasks" + (f", about {_round(lines):,} lines of code going by what was built here before" if lines else ""), max(1, keep)


def too_big(repo: Path, cfg: dict, tasks: int, fix: bool = False) -> str:
    """Before the build: why this will be hard to review, "" when it will not. Lines are unknown then; tasks are not."""
    most, per = int((cfg.get("size") or {}).get("max_tasks") or 0), lines_per_task(repo, fix)
    lines = round(per * tasks, -2) if per else 0
    if not ((most and tasks > most) or (limit(cfg) and lines > limit(cfg))):
        return ""
    return (f"This will be a lot to review: {tasks} tasks" + (f", about {lines:,.0f} lines of code going by what was built here before" if lines else "")
            + f". One request should stay below {most} tasks and {limit(cfg):,} lines.")


def write_gitattributes(repo: Path) -> str:
    """The block that collapses generated files in a request (GitHub and GitLab). What it did: write | update | skip."""
    f = Path(repo) / ".gitattributes"
    old = f.read_text(encoding="utf-8") if f.exists() else ""
    block = "\n".join([BEGIN, *(f"{p} linguist-generated gitlab-generated" for p in COLLAPSED), END])
    if BEGIN in old and END in old:
        new = old[:old.index(BEGIN)] + block + old[old.index(END) + len(END):]
    else:
        new = (old.rstrip("\n") + "\n\n" if old.strip() else "") + block + "\n"
    if new == old:
        return "skip"
    f.write_text(new, encoding="utf-8")
    return "update" if old else "write"
