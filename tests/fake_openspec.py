#!/usr/bin/env python3
"""Fake OpenSpec CLI for tests: `--version`, `validate <id> ...`, `archive <id> --yes`.

$FAKE_OPENSPEC_INVALID set → validate fails. $FAKE_OPENSPEC_CALLS → every argv appended as a JSON line.
archive moves openspec/changes/<id> to openspec/changes/archive/<today>-<id> and appends each delta's requirements
to openspec/specs/<capability>/spec.md (enough for the tests; the real merge is OpenSpec's)."""
import datetime as dt
import json
import os
import re
import shutil
import sys
from pathlib import Path


def main() -> int:
    argv = sys.argv[1:]
    if os.environ.get("FAKE_OPENSPEC_CALLS"):
        with open(os.environ["FAKE_OPENSPEC_CALLS"], "a") as f:
            f.write(json.dumps(argv) + "\n")
    if argv[:1] == ["--version"]:
        print(os.environ.get("FAKE_OPENSPEC_VERSION", "2.2.0"))
        return 0
    if argv[:1] == ["validate"]:
        if os.environ.get("FAKE_OPENSPEC_INVALID"):
            print(f"✗ Change '{argv[1]}' has issues\n  ERROR specs/x/spec.md: Requirement must have at least one scenario")
            return 1
        print(f"Change '{argv[1]}' is valid")
        return 0
    if argv[:1] == ["archive"]:
        cid = argv[1]
        src = Path("openspec/changes") / cid
        if not src.is_dir():
            print(f"Change '{cid}' not found", file=sys.stderr)
            return 1
        for spec in sorted((src / "specs").rglob("spec.md")):
            cap = spec.parent.relative_to(src / "specs")
            dest = Path("openspec/specs") / cap / "spec.md"
            dest.parent.mkdir(parents=True, exist_ok=True)
            body = spec.read_text()
            reqs = re.split(r"^## (?:ADDED|MODIFIED) Requirements\s*$", body, flags=re.MULTILINE)[-1]
            head = dest.read_text() if dest.exists() else f"# {cap} Specification\n\n## Requirements\n"
            dest.write_text(head.rstrip() + "\n\n" + reqs.strip() + "\n")
        target = Path("openspec/changes/archive") / f"{dt.date.today().isoformat()}-{cid}"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(target))
        print(f"Change '{cid}' archived as '{target.name}'.")
        return 0
    print(f"fake openspec: unsupported {argv}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
