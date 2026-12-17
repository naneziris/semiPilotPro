"""What has to be running before semiPilot builds: `ready:` and `environment:` in .semipilot/config.yaml.

    ready:
      - name: Docker is running
        cmd: docker info
        fix: Open Docker Desktop and wait until it says it is running.
      - name: Supabase is running
        cmd: npx supabase status
        start: npx supabase start        # semiPilot runs this itself when `cmd` fails
    environment:
      from: npx supabase status -o env   # prints NAME="value" lines
      names: {LOCAL_ANON_KEY: ANON_KEY}  # what your checks need: what the command calls it

A database that is down or a key that is missing looks like broken code to an agent, and every attempt to repair it
costs money. So this is looked at before the approval, and again whenever a check fails.

`names` is a list on purpose: only what is named there reaches the checks and the agents. Values are never printed.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Callable

from .activity import Activity

LOOK_SECONDS, START_SECONDS = 60, 600
LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*?)\s*$")


def _run(cmd: str, repo: Path, timeout: int) -> tuple[bool, str]:
    try:
        r = subprocess.run(cmd, shell=True, cwd=repo, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return False, ""
    return r.returncode == 0, r.stdout


def configured(cfg: dict) -> bool:
    return bool(cfg.get("ready") or (cfg.get("environment") or {}).get("names"))


def problems(cfg: dict, repo: Path, say: Callable = lambda *_: None) -> list[dict]:
    """What is missing: [{"name", "fix"}], in order. [] = everything is there, and the environment is filled."""
    for item in cfg.get("ready") or []:
        if not isinstance(item, dict) or not item.get("cmd"):
            continue
        name = str(item.get("name") or item["cmd"])
        with Activity(f"looking: {name}"):
            ok = _run(str(item["cmd"]), repo, LOOK_SECONDS)[0]
        if not ok and item.get("start"):
            say(f"Not yet: {name}. Starting it…")
            with Activity(f"starting: {name}"):
                _run(str(item["start"]), repo, START_SECONDS)
                ok = _run(str(item["cmd"]), repo, LOOK_SECONDS)[0]
        if not ok:  # what comes after it usually needs it: one thing to fix at a time
            return [{"name": name, "fix": str(item.get("fix") or (f"`{item['start']}` did not help: run it yourself to see why."
                                                                  if item.get("start") else f"`{item['cmd']}` has to work."))}]
    return _environment(cfg, repo)


def _environment(cfg: dict, repo: Path) -> list[dict]:
    e = cfg.get("environment") or {}
    names = e.get("names") or {}
    if not names:
        return []
    found = {}
    if e.get("from"):
        for line in _run(str(e["from"]), repo, LOOK_SECONDS)[1].splitlines():
            m = LINE.match(line)
            if m:
                found[m.group(1)] = m.group(2).strip().strip("\"'")
    for mine, theirs in names.items():
        if found.get(str(theirs)):
            os.environ[str(mine)] = found[str(theirs)]
    return [{"name": f"{mine} is set", "fix": f"`{e.get('from') or 'your shell'}` gave no {theirs}."}
            for mine, theirs in names.items() if not os.environ.get(str(mine))][:1]
