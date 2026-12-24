"""The plan of a full build, read from the change's own `tasks.md`.

The drafter has read the code when it writes the task list, and a critic and a person read that list. When every item also says
which files it changes and which checks prove it, a script can turn it into the plan the loop works with, and no planner has to
read everything again to say it a second time:

    - [ ] 1.1 Count the sets already done and tell the model. …
      - Files: `src/lib/training/avoid.ts`, `src/lib/ai/adjust/context.ts`
      - Checks: `todays_workout_tells_logged_sets`
      - Creates: `groupSets(plan: Exercise[], sets: LoggedSet[]): SessionExercise[]`
      - Needs: 1.2

`Creates` (public names, for whoever writes the tests) and `Needs` (default: the item before it) are optional. A list that is
incomplete goes to the planner, as before.
"""
from __future__ import annotations

import fnmatch
import re


def _names(text: str) -> list[str]:
    """`a`, `b` or a, b."""
    text = re.sub(r"<!--.*?-->", "", text)  # a template line nobody filled in
    found = re.findall(r"`([^`]+)`", text) or re.split(r"[,\s]+", text)
    return list(dict.fromkeys(x.strip().strip(".,;") for x in found if x.strip(" .,;")))


def _title(body: str) -> str:
    """The item's first sentence, short enough for a commit subject."""
    text = " ".join(body.split())
    m = re.match(r"(.{3,}?)(?:[.;:](?:\s|$)|\s\()", text)
    text = m.group(1) if m else text
    return text if len(text) <= 90 else text[:89].rsplit(" ", 1)[0] + "…"


def _is_test(path: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(path, p) or fnmatch.fnmatch(path, p.replace("**/", "")) for p in patterns)


def has_facts(items: list) -> bool:
    """Was this list written to be a plan? (One without any of the lines comes from before 0.9.9, or from a person.)"""
    return any(it.facts for it in items if not it.done)


def from_items(feature: str, items: list, test_patterns: list[str] = ()) -> tuple[dict, list[str]]:
    """(plan, what is missing in the list). The loop's `validate_plan` checks the rest: sizes, coverage, unknown refs."""
    open_, errors, tasks = [it for it in items if not it.done], [], []
    ids = {it.id: f"T{n}" for n, it in enumerate(open_, 1)}
    finished = {it.id for it in items if it.done}
    before = None
    for it in open_:
        tid, f = ids[it.id], it.facts
        files = [x for x in _names(f.get("files", "")) if not _is_test(x, list(test_patterns)) and not x.startswith("docs/cards/")]
        checks = [re.sub(r"^\[?check:\s*|\]$", "", x) for x in _names(f.get("checks", ""))]
        errors += [f"item {it.id} has no `Files:`"] if not files else []
        errors += [f"item {it.id} has no `Checks:`"] if not checks else []
        needs = f.get("needs")
        if needs is None:
            deps = [before] if before else []
        else:
            wanted = re.findall(r"\d+(?:\.\d+)*", needs)
            errors += [f"item {it.id} needs {w}, which is no item" for w in wanted if w not in ids and w not in finished]
            deps = [ids[w] for w in wanted if w in ids]
        tasks.append({"id": tid, "title": _title(it.body) or it.id, "description": it.body.strip() or it.text, "depends_on": deps,
                      "expected_files": files, "acceptance_checks": checks, "size": "M", "covers": [it.id],
                      **({"interfaces": re.findall(r"`([^`]+)`", f["creates"]) or [f["creates"]]} if f.get("creates") else {})})
        before = tid
    return {"feature": feature, "tasks": tasks}, errors + ([] if tasks else ["tasks.md has no open item"])
