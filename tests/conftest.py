import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from semipilot import orchestrator as orch
from semipilot import openspec as osm
from semipilot.config import load_config
from semipilot.initcmd import schema_source

HERE = Path(__file__).resolve().parent
FAKE = HERE / "fake_agent.py"
FAKE_OPENSPEC = HERE / "fake_openspec.py"
FEATURE = "calc"
HARNESSES = ("copilot", "claude")

# Error text each harness really prints (Copilot: seeded patterns; Claude Code: documented strings).
ERRORS = {
    "copilot": {"transient": "Error: 502 Bad Gateway", "outage": "503 Service Unavailable",
                "fatal": "HTTP 401 Unauthorized: bad credentials",
                "quota": "Copilot premium request quota exceeded for this billing period"},
    "claude": {"transient": "API Error: 500 Internal server error", "outage": "API Error: Repeated 529 Overloaded errors",
               "fatal": "Not logged in · Please run /login",
               "quota": "You've hit your session limit · resets 3:45pm"},
}

CHANGE_PROPOSAL = """# Proposal: Calc

## Why

The project needs two tiny pure functions.

## What Changes

- Add `add` and `mul`.

## Capabilities

### New Capabilities
- `calc`: arithmetic helpers

### Modified Capabilities

## Impact

- New calc package.

## Risk

low — the tests would not catch overflow on very large integers.
"""

CHANGE_SPEC = """# Spec Delta

## Purpose

Arithmetic helpers the rest of the project builds on.

## ADDED Requirements

### Requirement: Addition
The system SHALL add two integers.

#### Scenario: Sum of two numbers [check: test_add]
- **WHEN** add is called with 2 and 3
- **THEN** it returns 5

### Requirement: Multiplication
The system SHALL multiply two integers.

#### Scenario: Product of two numbers [check: test_mul]
- **WHEN** mul is called with 2 and 3
- **THEN** it returns 6
"""

CHANGE_TASKS = """# Tasks

## 1. Arithmetic

- [ ] 1.1 Add the add function; verify test_add passes
- [ ] 1.2 Add the mul function; verify test_mul passes
"""

NO_QUESTIONS = "# Open questions — calc\n\nNone — the spec is complete enough to plan.\n"

QUESTIONS = """# Open questions — calc

## Q1 — Integer or float?
- Question: Should add() accept floats?
- Why it matters: changes the type hints and the tests
- Recommended default: ints only
- Answer:
"""

PLAN = {
    "feature": "calc",
    "tasks": [
        {"id": "T1", "title": "add function", "description": "Create calc/add.py with add(a, b).",
         "depends_on": [], "expected_files": ["calc/__init__.py", "calc/add.py"],
         "acceptance_checks": ["test_add"], "size": "S", "interfaces": ["calc.add:add(a: int, b: int) -> int"]},
        {"id": "T2", "title": "mul function", "description": "Create calc/mul.py with mul(a, b).",
         "depends_on": ["T1"], "expected_files": ["calc/mul.py"],
         "acceptance_checks": ["test_mul"], "size": "S", "interfaces": ["calc.mul:mul(a: int, b: int) -> int"]},
    ],
}

TEST_FILE_GOOD = "from calc.add import add\n\ndef test_add():\n    assert add(2, 3) == 5\n"
TEST_FILE_MUL = "from calc.mul import mul\n\ndef test_mul():\n    assert mul(2, 3) == 6\n"
ADD_OK = "def add(a, b):\n    return a + b\n"
ADD_BAD = "def add(a, b):\n    return a - b\n"
MUL_OK = "def mul(a, b):\n    return a * b\n"
ACCEPT = {"exit": 0, "stdout": json.dumps({"verdict": "accept", "issues": []})}
REVIEW_OK = {"verdict": "ship", "summary": "Two pure functions with one test each; nothing a human must know.",
             "rubric": [{"id": "spec_fidelity", "score": "pass", "evidence": "calc/add.py:1 — returns a + b"}],
             "findings": [], "read_first": ["calc/add.py — the only logic"]}


def task_of(prompt: str) -> str:
    """The task part of a loop prompt (after the role definition, if any)."""
    return prompt.split("\n# Your task\n", 1)[-1]


def step(exit=0, stdout="OK", stderr="", actions=None, claude_json=None):
    return {"exit": exit, "stdout": stdout, "stderr": stderr, "actions": actions or [], "claude_json": claude_json}


def write(path, content):
    return {"write": path, "content": content}


def write_change(change_dir: Path, risk: str = "low", **lines) -> None:
    """The `calc` change: two requirements, one tagged scenario each. `lines`: proposal lines such as Type="fix"."""
    (change_dir / "specs" / "calc").mkdir(parents=True, exist_ok=True)
    (change_dir / ".openspec.yaml").write_text("schema: semipilot\ncreated: 2026-12-01\n")
    extra = "".join(f"\n{k.capitalize()}: {v}\n" for k, v in lines.items())
    (change_dir / "proposal.md").write_text(CHANGE_PROPOSAL.replace("low —", f"{risk} —") + extra)
    (change_dir / "specs" / "calc" / "spec.md").write_text(CHANGE_SPEC)
    (change_dir / "design.md").write_text("# Design\n\n## Context\n\nTwo modules.\n")
    (change_dir / "tasks.md").write_text(CHANGE_TASKS)


class Harness:
    """A throwaway repo with `calc` as an approved OpenSpec change (semipilot schema)."""
    covers = False  # must a plan name the tasks.md items it covers?

    def __init__(self, tmp_path: Path, subdir: str = "", harness: str = "copilot", approve: bool = True):
        self.harness = harness
        self.err = ERRORS[harness]
        # subdir="apps/api": the project is a subfolder of the git repository (monorepo layout)
        self.git_root = tmp_path / "repo"
        self.repo = self.git_root / subdir if subdir else self.git_root
        self.repo.mkdir(parents=True)
        self.state = tmp_path / "state"
        self.scenario_path = tmp_path / "scenario.json"
        self.calls_path = tmp_path / "calls.jsonl"
        os.environ["FAKE_AGENT_SCENARIO"] = str(self.scenario_path)
        os.environ["FAKE_AGENT_CALLS"] = str(self.calls_path)
        self._git("init", "-q", "-b", "main")
        self._git("config", "user.email", "t@t")
        self._git("config", "user.name", "t")
        os_dir = self.repo / "openspec"
        (os_dir / "specs").mkdir(parents=True)
        (os_dir / "changes" / "archive").mkdir(parents=True)
        (os_dir / "config.yaml").write_text("schema: semipilot\n")
        shutil.copytree(schema_source(), os_dir / "schemas" / "semipilot")
        self.change_dir = os_dir / "changes" / FEATURE
        write_change(self.change_dir)
        self.feat = self.change_dir / "semipilot"
        if approve:
            self.approve()
        (self.repo / ".semipilot").mkdir()
        (self.repo / ".semipilot" / ".gitignore").write_text("runs/\nlast-run\n")
        (self.git_root / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n")
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "init")
        self.cfg = load_config(self.repo)
        self.cfg["harness"] = harness
        self.cfg["plan_critics"] = {**self.cfg["plan_critics"], "low": ["plan-fidelity-critic", "plan-critic"]}  # both, so the engine tests see both
        self.cfg["runner"]["command"] = f"{sys.executable} {FAKE}"
        self.cfg["runner"]["call_timeout_seconds"] = 30
        self.cfg["state_dir"] = str(self.state)
        self.cfg["infra"].update({"backoff_start_seconds": 0.01, "backoff_cap_seconds": 0.02})
        # never read the real ~/.copilot of whoever runs the tests
        self.cfg["harnesses"]["copilot"]["usage"]["session_state_dir"] = str(tmp_path / "copilot-sessions")
        self.cfg["checks"] = [
            # syntax check without writing .pyc files: compileall's bytecode could outlive a same-size, same-second
            # rewrite of a module between two attempts and make the tests see the old code
            {"name": "build", "cmd": f"{sys.executable} -c \"import ast,pathlib; [ast.parse(p.read_text()) for p in pathlib.Path('calc').rglob('*.py')]\""},
            {"name": "tests", "cmd": f"{sys.executable} -B -m pytest -q -p no:cacheprovider {{task_tests}}"},
        ]
        self.cfg["openspec"] = {"command": f"{sys.executable} {FAKE_OPENSPEC}", "validate": True, "strict": False,
                                "require_tasks_coverage": self.covers, "eval_on_archive": True}
        self.os_calls = tmp_path / "openspec-calls.jsonl"
        os.environ["FAKE_OPENSPEC_CALLS"] = str(self.os_calls)
        os.environ.pop("FAKE_OPENSPEC_INVALID", None)
        self.sleeps = []

    def approve(self):
        c = osm.find(self.repo, FEATURE)
        c.write_approval("Tester <t@t>", c.risk()[0] or "low")

    def _git(self, *a):
        return subprocess.run(["git", *a], cwd=self.git_root, capture_output=True, text=True, check=True).stdout

    def git(self, *a):
        return self._git(*a)

    def scenario(self, implementer_t1=None, implementer_t2=None, test_writer=None, planner=None, critics=None,
                 questions=None, extra=None, reviewer=None):
        responses = {
            "questions-only mode": questions or [step(stdout=NO_QUESTIONS)],
            "Output \\*\\*only\\*\\* a JSON object matching": planner or [step(stdout=json.dumps(PLAN))],
            "You are the plan-fidelity critic": critics or [ACCEPT],
            "You are the plan-critic": critics or [ACCEPT],
            "You are the test-writer": test_writer or [step(actions=[write("tests/test_calc.py", TEST_FILE_GOOD), write("tests/test_mul.py", TEST_FILE_MUL)])],
            "Implement \\*\\*only task T1\\*\\*": implementer_t1 or [step(actions=[write("calc/__init__.py", ""), write("calc/add.py", ADD_OK)])],
            "Implement \\*\\*only task T2\\*\\*": implementer_t2 or [step(actions=[write("calc/mul.py", MUL_OK)])],
            "You are the reviewer": reviewer or [step(stdout=json.dumps(REVIEW_OK))],
        }
        responses.update(extra or {})
        self.scenario_path.write_text(json.dumps({"responses": responses}))
        counters = Path(str(self.scenario_path) + ".counters")
        if counters.exists():
            counters.unlink()

    def loop(self, cfg=None):
        return orch.Loop(self.repo, cfg or self.cfg, FEATURE, sleep_fn=self.sleeps.append)

    def set_spec(self, **kw):
        """Rewrite the change with another risk tier or proposal lines (risk="medium", type="fix"), approve, commit."""
        write_change(self.change_dir, **kw)
        self.approve()
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "spec")

    def do(self, fn):
        """Run a Loop method from inside the project, like the CLI does."""
        return self._in_repo(fn)

    def _in_repo(self, fn):
        cwd = os.getcwd()
        os.chdir(self.repo)  # the fake copilot writes relative paths, like the real CLI in cwd
        try:
            return fn()
        finally:
            os.chdir(cwd)

    def run(self, cfg=None, **kw):
        o = self.loop(cfg)
        return o, self._in_repo(lambda: o.run(**kw))

    def resume(self, cfg=None):
        o = self.loop(cfg)
        return o, self._in_repo(lambda: o.resume())

    def progress(self):
        return json.loads((self.feat / "implementation-progress.json").read_text())

    def task(self, tid):
        return next(t for t in self.progress()["tasks"] if t["id"] == tid)

    def calls(self):
        if not self.calls_path.exists():
            return []
        return [json.loads(l) for l in self.calls_path.read_text().splitlines()]

    def log(self):
        return self._git("log", "--oneline")

    def report(self):
        return (self.feat / "report.md").read_text()


@pytest.fixture(params=HARNESSES)
def h(tmp_path, request):
    """A throwaway repo with an approved spec; every test using it runs once per supported harness."""
    return Harness(tmp_path, harness=request.param)


@pytest.fixture
def hc(tmp_path):
    """The same throwaway repo on the Copilot harness only — for behaviour that does not depend on the agent CLI."""
    return Harness(tmp_path, harness="copilot")


@pytest.fixture(params=HARNESSES)
def h_sub(tmp_path, request):
    """Same, with the project in apps/api/ of a monorepo whose git root has a sibling app."""
    hs = Harness(tmp_path, subdir="apps/api", harness=request.param)
    (hs.git_root / "apps" / "web").mkdir(parents=True)
    (hs.git_root / "apps" / "web" / "index.js").write_text("// sibling app\n")
    hs._git("add", "-A")
    hs._git("commit", "-q", "-m", "sibling app")
    return hs


# ---------------------------------------------------------------- OpenSpec changes (0.5)
PLAN_OS = json.loads(json.dumps(PLAN))
PLAN_OS["tasks"][0]["covers"] = ["1.1"]
PLAN_OS["tasks"][1]["covers"] = ["1.2"]


class OpenSpecHarness(Harness):
    """The same repo, where the plan must cover every tasks.md item (the default in real projects)."""
    covers = True

    def __init__(self, tmp_path: Path, harness: str = "copilot", approve: bool = True):
        super().__init__(tmp_path, harness=harness, approve=approve)

    def scenario(self, planner=None, **kw):
        super().scenario(planner=planner or [step(stdout=json.dumps(PLAN_OS))], **kw)

    def change(self):
        return osm.find(self.repo, FEATURE)

    def ticks(self, ref="HEAD"):
        text = self._git("show", f"{ref}:openspec/changes/{FEATURE}/tasks.md")
        return [l.split("] ", 1)[1].split()[0] for l in text.splitlines() if l.strip().startswith("- [x]")]


@pytest.fixture(params=HARNESSES)
def hs(tmp_path, request):
    """A throwaway repo whose feature is an approved OpenSpec change; runs once per supported harness."""
    return OpenSpecHarness(tmp_path, harness=request.param)


@pytest.fixture
def hsc(tmp_path):
    """The OpenSpec repo on the Copilot harness only."""
    return OpenSpecHarness(tmp_path, harness="copilot")


@pytest.fixture(autouse=True)
def no_real_openspec(monkeypatch):
    """`semipilot init` must not find an OpenSpec CLI that happens to be installed on this machine."""
    from semipilot import initcmd
    monkeypatch.setattr(initcmd, "init_openspec", lambda repo: False)
