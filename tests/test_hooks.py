"""`semipilot hooks`: Claude Code hooks for interactive sessions (hooks.py). The guard script is run exactly as Claude
Code runs it — a separate `python3` process, the event as JSON on stdin, exit 2 + stderr to block — with nothing but
the standard library on its path."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from semipilot import cli, guard, hooks
from semipilot.config import load_config
from semipilot.initcmd import init

TOOLS = Path(__file__).resolve().parent


@pytest.fixture
def proj(tmp_path):
    repo = tmp_path / "proj"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    return repo


def run_hook(repo, mode, event, env_extra=None):
    """Run the installed guard script like Claude Code does: no semipilot on the path, project dir in the env."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["CLAUDE_PROJECT_DIR"] = str(repo)
    env.update(env_extra or {})
    r = subprocess.run([sys.executable, "-I", str(repo / ".claude/hooks/semipilot_guard.py"), mode],
                       input=json.dumps(event), capture_output=True, text=True, cwd=repo, env=env)
    return r.returncode, r.stderr


def settings(repo, name="settings.json"):
    return json.loads((repo / ".claude" / name).read_text())


def test_install_writes_script_rules_and_settings(proj):
    cfg = load_config(proj)
    report = hooks.install(proj, cfg)
    assert {p.name for _, p in report} == {"semipilot_guard.py", "semipilot-guard.json", "settings.json"}
    s = settings(proj)
    [pre] = s["hooks"]["PreToolUse"]
    assert pre["matcher"] == hooks.PRE_MATCHER and "semipilot_guard.py\" pre" in pre["hooks"][0]["command"]
    assert "PostToolUse" not in s["hooks"]                                   # no after_edit commands configured
    assert "Read(**/.env)" in s["permissions"]["deny"] and "Bash(vercel *)" in s["permissions"]["deny"]
    assert hooks.status(proj, cfg) == {"installed": True, "current": True, "settings": ".claude/settings.json"}
    assert all(a == "skip" for a, _ in hooks.install(proj, cfg))           # idempotent


def test_install_keeps_what_was_there_and_remove_restores_it(proj):
    own = {"model": "x", "permissions": {"deny": ["Bash(rm -rf *)"], "allow": ["Bash(npm test)"]},
           "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "my-hook"}]}]}}
    (proj / ".claude").mkdir()
    (proj / ".claude/settings.json").write_text(json.dumps(own))
    cfg = load_config(proj)
    hooks.install(proj, cfg)
    s = settings(proj)
    assert s["model"] == "x" and s["permissions"]["allow"][0] == "Bash(npm test)"
    assert s["permissions"]["deny"][0] == "Bash(rm -rf *)" and len(s["hooks"]["PreToolUse"]) == 2
    cfg["protect"]["commands"] = ["terraform apply"]                       # a narrower rule set: old rules go
    hooks.install(proj, cfg)
    deny = settings(proj)["permissions"]["deny"]
    assert "Bash(terraform apply *)" in deny and "Bash(vercel *)" not in deny and "Bash(rm -rf *)" in deny
    hooks.remove(proj, cfg)
    assert settings(proj) == own
    assert not (proj / ".claude/hooks/semipilot_guard.py").exists()


def test_private_mode_uses_the_local_settings_file(proj):
    cfg = load_config(proj)
    cfg["private"] = True
    hooks.install(proj, cfg)
    assert not (proj / ".claude/settings.json").exists() and settings(proj, "settings.local.json")["hooks"]


def test_status_notices_a_changed_config(proj):
    cfg = load_config(proj)
    hooks.install(proj, cfg)
    cfg["protect"]["paths"] = [".env", "config/prod.yml"]
    assert hooks.status(proj, cfg)["current"] is False


# ---------------------------------------------------------------- each block, shown by running the hook
@pytest.mark.parametrize("event,why", [
    ({"tool_name": "Read", "tool_input": {"file_path": "{repo}/.env.local"}}, "hold credentials"),
    ({"tool_name": "Edit", "tool_input": {"file_path": "{repo}/certs/k.pem"}}, "hold credentials"),
    ({"tool_name": "Grep", "tool_input": {"pattern": "KEY", "path": ".env"}}, "hold credentials"),
    ({"tool_name": "Bash", "tool_input": {"command": "cat .env | head"}}, "hold credentials"),
    ({"tool_name": "Bash", "tool_input": {"command": "npx vercel --prod"}}, "deploys and environment variables"),
    ({"tool_name": "Bash", "tool_input": {"command": "supabase db push"}}, "linked (remote) database"),
    ({"tool_name": "Bash", "tool_input": {"command": "git push origin main"}}, "reviewed merge request"),
    ({"tool_name": "Bash", "tool_input": {"command": "git add -A && git push"}}, "reviewed merge request"),
])
def test_the_hook_blocks_with_why_and_way_forward(proj, event, why):
    hooks.install(proj, load_config(proj))
    event = json.loads(json.dumps(event).replace("{repo}", str(proj)))
    code, err = run_hook(proj, "pre", event)
    assert code == 2, err
    assert err.startswith("semipilot guard blocked") and why in err and "Way forward:" in err


@pytest.mark.parametrize("event", [
    {"tool_name": "Read", "tool_input": {"file_path": "src/env.ts"}},
    {"tool_name": "Write", "tool_input": {"file_path": "src/app.ts", "content": "x"}},
    {"tool_name": "Bash", "tool_input": {"command": "npm test && git status"}},
    {"tool_name": "Bash", "tool_input": {"command": "git push -u origin feat/x"}},
    {"tool_name": "WebFetch", "tool_input": {"url": "https://example.com"}},
])
def test_the_hook_lets_ordinary_work_through(proj, event):
    hooks.install(proj, load_config(proj))
    subprocess.run(["git", "checkout", "-q", "-b", "feat/x"], cwd=proj)
    assert run_hook(proj, "pre", event) == (0, "")


def test_push_with_no_refspec_is_judged_by_the_current_branch(proj):
    hooks.install(proj, load_config(proj))
    (proj / "f").write_text("x")
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "x", "--allow-empty"], cwd=proj)
    assert run_hook(proj, "pre", {"tool_name": "Bash", "tool_input": {"command": "git push"}})[0] == 2   # on main
    subprocess.run(["git", "checkout", "-q", "-b", "feat/y"], cwd=proj)
    assert run_hook(proj, "pre", {"tool_name": "Bash", "tool_input": {"command": "git push"}})[0] == 0


def test_after_edit_runs_the_formatter_and_reports_a_failing_linter(proj):
    cfg = load_config(proj)
    cfg["hooks"]["after_edit"] = [f"{sys.executable} -c \"import sys,pathlib; p=pathlib.Path(sys.argv[1]); "
                                  f"p.write_text(p.read_text().upper())\" {{file}}",
                                  f"{sys.executable} -c \"import sys,pathlib; "
                                  f"sys.exit('lint: TODO left in ' + sys.argv[1] if 'TODO' in pathlib.Path(sys.argv[1]).read_text() else 0)\" {{file}}"]
    hooks.install(proj, cfg)
    assert settings(proj)["hooks"]["PostToolUse"][0]["matcher"] == hooks.POST_MATCHER
    (proj / "a.txt").write_text("hello\n")
    assert run_hook(proj, "post", {"tool_name": "Write", "tool_input": {"file_path": str(proj / "a.txt")}}) == (0, "")
    assert (proj / "a.txt").read_text() == "HELLO\n"                         # formatted
    (proj / "b.txt").write_text("todo\n")
    code, err = run_hook(proj, "post", {"tool_name": "Edit", "tool_input": {"file_path": str(proj / "b.txt")}})
    assert code == 2 and "failed after the edit of b.txt" in err and "lint: TODO left in b.txt" in err


def test_missing_rules_file_says_so_without_blocking(proj):
    hooks.install(proj, load_config(proj))
    (proj / ".claude/hooks/semipilot-guard.json").unlink()
    code, err = run_hook(proj, "pre", {"tool_name": "Bash", "tool_input": {"command": "vercel"}})
    assert code == 1 and "run `semipilot hooks`" in err


def test_the_installed_script_is_guard_py(proj):
    hooks.install(proj, load_config(proj))
    assert (proj / ".claude/hooks/semipilot_guard.py").read_text() == Path(guard.__file__).read_text()


# ---------------------------------------------------------------- init and the command line
def test_init_for_claude_installs_hooks_and_copilot_does_not(tmp_path):
    for harness, expected in (("claude", True), ("copilot", False)):
        repo = tmp_path / harness
        repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        init(repo, harness=harness)
        assert (repo / ".claude/hooks/semipilot_guard.py").exists() is expected
    repo = tmp_path / "nohooks"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    init(repo, harness="claude", hooks=False)
    assert not (repo / ".claude/hooks").exists()


def test_cli_hooks_check_and_remove(proj, capsys):
    run = lambda *a: cli.main(["--repo", str(proj), *a])
    (proj / ".semipilot").mkdir()
    (proj / ".semipilot/config.yaml").write_text("harness: claude\n")
    assert run("hooks", "--check") == 1
    assert run("hooks") == 0 and run("hooks", "--check") == 0
    (proj / ".semipilot/config.yaml").write_text("harness: claude\nprotect:\n  paths: ['.env']\n")
    assert run("hooks", "--check") == 1 and "out of date" in capsys.readouterr().out
    assert run("hooks", "--remove") == 0 and run("hooks", "--check") == 1
