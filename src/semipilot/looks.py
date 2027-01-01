"""A change of the look only: what scripts check when there are no specs, no locked tests and no critic.

Spacing, sizes, colours, the order of what is there already: the person judges that with their eyes, and 200 scenarios about it cost
more than the change. So one agent makes it, and everything here answers one question: is it really only the look? If not, it is
built the normal way. Nothing here needs a model.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Callable, Optional

from . import risk as risk_mod
from . import size

SPECS = "openspec/specs/"
TITLE = re.compile(r"""\b(?:it|test|describe)(?:\.\w+)*(?:\([^()\n]*\))?\(\s*(["'`])(.+?)\1|^\s*(?:async\s+)?def\s+(test\w*)|\bfunc\s+(Test\w*)""", re.MULTILINE)
SKIP = re.compile(r"\.(?:skip|only|todo|fails)\b|\b(?:xit|xtest|xdescribe|fit|fdescribe)\s*\(|mark\.(?:skip|xfail)|t\.Skip\(")
ASSERT = re.compile(r"\bexpect\s*\(|\bassert\b|\bassert\w*\(")
CONDITION = re.compile(r"(?:&&|\|\||\?)$|^if\b")
STYLE = re.compile(r"\b(?:className|class|style)=\{")
HIDES = re.compile(r"\b(?:hidden|invisible|sr-only|display|visibility|opacity(?:-0)?|collapse)\b")
REF = re.compile(r"\[check:\s*`?([^`\]]+?)`?\s*\]")


def settings(cfg: dict) -> dict:
    return cfg.get("look") or {}


def on(cfg: dict) -> bool:
    return int(settings(cfg).get("max_lines") or 0) > 0


def _any(f: str, patterns: list) -> bool:
    return any(risk_mod.path_matches(f, p) for p in patterns or [])


def sort_files(files: list[str], cfg: dict) -> dict[str, list[str]]:
    """{"code", "tests", "specs", "other"}"""
    out: dict[str, list[str]] = {"code": [], "tests": [], "specs": [], "other": []}
    for f in files:
        kind = ("tests" if size._match(f, (cfg.get("tests") or {}).get("patterns") or []) else "specs" if f.startswith(SPECS) and f.endswith("/spec.md")
                else "code" if _any(f, settings(cfg).get("files") or []) else "other")
        out[kind].append(f)
    return out


def _without_styles(text: str) -> str:
    """Without `className={…}` and `style={…}`: which class a part gets is the look. Kept when one of them hides the part."""
    out, at = [], 0
    for m in STYLE.finditer(text):
        if m.start() < at:
            continue
        depth, i = 1, m.end()
        while i < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        if depth or HIDES.search(text[m.end():i]):
            continue
        out.append(text[at:m.start()])
        at = i
    return "".join(out) + text[at:]


def behaviour(text: str, cfg: dict) -> Counter:
    """What makes a screen do something, counted: handlers, state, links, requests. Moving a part keeps the count."""
    found, text = Counter(), _without_styles(text)
    for p in settings(cfg).get("behaviour") or []:
        found.update(m.group(0).lstrip("> \n\t") for m in re.finditer(p, text))
    return found


def more_than_look(files: dict[str, list[str]], lines: int, cfg: dict, old: Callable[[str], str], new: Callable[[str], str]) -> list[str]:
    """Why this is not only the look. [] = it is. `old` and `new` give a file's text before and now."""
    out, most = [], int(settings(cfg)["max_lines"])
    if files["other"]:
        out.append("it changes files that are not about the look: " + ", ".join(files["other"][:5]))
    _, risky = risk_mod.escalation(files["code"] + files["tests"], cfg)
    if risky:
        out.append("it changes files that your project calls risky: " + ", ".join(risky[:5]))
    if lines > most:
        out.append(f"{lines} changed lines, and a change of the look has at most {most}")
    before, after = Counter(), Counter()
    for f in files["code"]:
        before += behaviour(old(f), cfg)
        after += behaviour(new(f), cfg)
    differs = sorted((before - after) + (after - before))
    if differs:
        out.append("it changes what a screen does, not only how it looks: " + ", ".join(f"`{x.strip()}`" + (" (a condition)" if CONDITION.search(x.strip()) else "") for x in differs[:5]))
    return out


def _titles(text: str) -> Counter:
    return Counter(next(g for g in m.groups()[1:] if g) for m in TITLE.finditer(text))


def test_problem(f: str, old: Optional[str], new: Optional[str]) -> str:
    """A test may follow the new look. It may not go away, be skipped, or check less."""
    if old is None:
        return f"{f} is a new test file: a change of the look adds none"
    if new is None:
        return f"{f} is gone: no test may be removed"
    lost = _titles(old) - _titles(new)
    if lost:
        return f"{f}: these tests are gone or renamed: " + ", ".join(list(lost)[:3])
    if len(SKIP.findall(new)) > len(SKIP.findall(old)):
        return f"{f}: a test is skipped"
    if len(ASSERT.findall(new)) < len(ASSERT.findall(old)):
        return f"{f}: it checks less than before"
    return ""


def spec_problem(f: str, old: Optional[str], new: Optional[str]) -> str:
    """A lasting spec may follow the new look in its words. Its rules stay as many, with the same check refs."""
    if old is None or new is None:
        return f"{f}: no spec may be added or removed here"
    for what, rx in (("requirements", r"^### "), ("scenarios", r"^#### "), ("steps", r"^\s*- \*\*")):
        if len(re.findall(rx, old, re.MULTILINE)) != len(re.findall(rx, new, re.MULTILINE)):
            return f"{f}: the number of {what} changed"
    return f"{f}: the check refs changed" if Counter(REF.findall(old)) != Counter(REF.findall(new)) else ""
