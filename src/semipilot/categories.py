"""What kind of work a plan task is (`task_categories` in the config), so that the cost and reliability of each kind can be
compared, and a cheaper model tried where one kind never needs the stronger one.

Where a category comes from, in order:
  1. the planner's label, when it names a category from the list;
  2. the files the task changes, by the paths of each category (the first category that owns most of them). This is a script:
     it costs nothing and labels plans written before labels existed;
  3. `other`, with the planner's own name for it (`other: emails`).

New categories are never made up on the way: names that drift (ui, screens, ui-screen) make the numbers useless. The overview
lists the `other` names, and suggests one for the list once it has come up three times. You decide.
"""
from __future__ import annotations

import fnmatch
from collections import Counter

SUGGEST_AFTER = 3


def names(cfg: dict) -> list[str]:
    return list((cfg.get("task_categories") or {}).keys())


def prompt_list(cfg: dict) -> str:
    """For the planner: one line per category."""
    cats = cfg.get("task_categories") or {}
    return "\n".join(f"  - `{n}`: {c.get('about', '')}" for n, c in cats.items()) or "  (none configured)"


def _match(path: str, pattern: str) -> bool:
    return fnmatch.fnmatch(path, pattern) or (pattern.startswith("**/") and fnmatch.fnmatch(path, pattern[3:]))


def by_files(files: list[str], cfg: dict, tests: list[str] = ()) -> str:
    counts: Counter = Counter()
    for f in files:
        if any(_match(f, p) for p in tests):
            continue
        for n, c in (cfg.get("task_categories") or {}).items():
            if any(_match(f, p) for p in c.get("paths") or []):
                counts[n] += 1
                break
    if not counts:
        return ""
    order = names(cfg)
    return max(counts, key=lambda n: (counts[n], -order.index(n)))


def of(task: dict, cfg: dict) -> str:
    label = str(task.get("category") or "").strip()
    if label in names(cfg):
        return label
    found = by_files(task.get("expected_files") or [], cfg, (cfg.get("tests") or {}).get("patterns") or [])
    if found:
        return found
    low = label.lower()
    if low.startswith("other"):
        rest = low[5:].strip(" :-")
        return f"other: {rest}" if rest else "other"
    return f"other: {low}" if low else "other"


def suggestions(cats: list[str]) -> list[tuple[str, int]]:
    c = Counter(x.split(":", 1)[1].strip() for x in cats if x.startswith("other:"))
    return [(n, k) for n, k in c.most_common() if k >= SUGGEST_AFTER]
