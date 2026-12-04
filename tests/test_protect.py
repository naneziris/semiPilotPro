"""The rules that must hold (`protect:`, guard.py): each one is shown to block, with a message that says why and what
to do next — in the loop's deny rules, in the change scan after every agent call, and in `semipilot chore`."""
import json

import pytest

from semipilot import guard
from semipilot.chore import Chore
from semipilot.config import load_config
from semipilot.harness import get_harness
from conftest import ADD_OK, TEST_FILE_GOOD, step, write

AWS_KEY = "AKIA" + "ABCDEFGHIJKLMNOP"          # split so this file itself never matches the pattern
ANTHROPIC_KEY = "sk-" + "ant-api03-" + "x" * 30
ADD_WITH_KEY = f"KEY = '{AWS_KEY}'\n\ndef add(a, b):\n    return a + b\n"


@pytest.fixture
def rules(tmp_path):
    return guard.from_config(load_config(tmp_path))


# ---------------------------------------------------------------- the rule matching itself
@pytest.mark.parametrize("path,blocked", [
    (".env", True), ("apps/web/.env", True), (".env.local", True), ("app/.env.production", True),
    ("certs/server.pem", True), ("deploy/id_rsa", True), ("secrets/db.txt", True), ("a/secrets/b/c.json", True),
    ("src/env.ts", False), ("docs/environment.md", False), ("src/secrets.ts", False), ("keys.md", False),
])
def test_protected_paths(rules, path, blocked):
    assert (guard.path_rule(rules, path) is not None) is blocked


def test_anchored_and_folder_patterns():
    assert guard.match_path("config/prod.json", "config/prod.json")
    assert not guard.match_path("x/config/prod.json", "config/prod.json")
    assert guard.match_path("x/config/prod.json", "**/config/prod.json")
    assert guard.match_path("vault/a/b", "vault/") and not guard.match_path("vault", "vault/")


@pytest.mark.parametrize("cmd,blocked", [
    ("vercel --prod", True), ("npx vercel deploy --prod", True), ("pnpm dlx vercel", True),
    ("cd web && VERCEL_ORG=x vercel env pull", True), ("echo ok; supabase db push", True),
    ("supabase db reset --linked", True), ("supabase db reset", False), ("supabase migration up", False),
    ("supabase migration up --db-url x --linked", True), ("gh pr merge 3", True), ("sudo glab mr merge", True),
    ("npm test", False), ("git status", False), ("grep -r vercel src", False),
])
def test_protected_commands(rules, cmd, blocked):
    assert (guard.command_rule(rules, cmd) is not None) is blocked


@pytest.mark.parametrize("cmd,branch,target", [
    ("git push origin main", "feat/x", "main"), ("git push origin HEAD:main", "feat/x", "main"),
    ("git push -f origin feat/x:refs/heads/master", "feat/x", "master"), ("git push", "main", "main"),
    ("git push origin HEAD", "main", "main"), ("git push -u origin feat/x", "feat/x", None),
    ("git push", "feat/x", None), ("git -C web push origin develop", "x", "develop"),
])
def test_push_to_protected_branches(rules, cmd, branch, target):
    assert guard.push_target(rules, cmd, branch) == target


def test_change_scan_names_the_place_never_the_value(rules):
    found = guard.scan_change(rules, ["src/a.ts", ".env"],
                              {"src/a.ts": [(7, f"const k = '{ANTHROPIC_KEY}'")], ".env": [(1, "X=1")]})
    assert [(f["kind"], f["file"], f.get("line")) for f in found] == [("paths", ".env", None), ("diff", "src/a.ts", 7)]
    assert found[1]["rule"] == "an Anthropic API key"           # not also reported as an OpenAI key
    msg = guard.describe(found)
    assert ANTHROPIC_KEY not in msg and ANTHROPIC_KEY[8:] not in msg
    assert "src/a.ts:7" in msg and "Way forward:" in msg and "protect.paths" in msg and "protect.diff_patterns" in msg


def test_pattern_paths_and_exclude(tmp_path):
    cfg = load_config(tmp_path)
    cfg["protect"]["diff_patterns"] = [{"name": "the service role key", "regex": "SERVICE_ROLE",
                                        "why": "app code runs as the user", "paths": ["app/", "lib/"],
                                        "exclude": ["*.test.ts"]}]
    rules = guard.from_config(cfg)
    added = {"app/page.tsx": [(1, "SERVICE_ROLE")], "scripts/admin.ts": [(1, "SERVICE_ROLE")],
             "lib/db.test.ts": [(1, "SERVICE_ROLE")]}
    found = guard.scan_change(rules, list(added), added)
    assert [f["file"] for f in found] == ["app/page.tsx"] and "app code runs as the user" in guard.describe(found)


def test_redact_and_validate(rules):
    assert guard.redact(rules, f"token={AWS_KEY} ok") == "token=[redacted: an AWS access key] ok"
    bad = guard.normalize({"diff_patterns": [{"name": "x", "regex": "("}]})
    assert guard.validate(bad) and "not a valid regular expression" in guard.validate(bad)[0]


def test_every_block_message_says_why_and_the_way_forward(rules):
    for tool, inp in (("Read", {"file_path": "/p/.env"}), ("Bash", {"command": "vercel --prod"}),
                      ("Bash", {"command": "cat secrets/x"}), ("Edit", {"file_path": "/p/k.pem"})):
        msg = guard.check_tool(rules, tool, inp, "/p")
        assert msg and "Why:" in msg and "Way forward:" in msg, (tool, inp)
    msg = guard.check_tool(rules, "Bash", {"command": "git push origin main"}, "/p", "feat/x")
    assert "Why:" in msg and "merge request" in msg
    assert guard.check_tool(rules, "Read", {"file_path": "/p/src/env.ts"}, "/p") is None
    assert guard.check_tool(rules, "Glob", {"pattern": "**/.env"}, "/p") is None   # listing names is not reading


# ---------------------------------------------------------------- the loop's deny rules
def test_claude_calls_deny_protected_paths_and_commands(tmp_path):
    cfg = load_config(tmp_path)
    cfg["harness"] = "claude"
    argv = get_harness(cfg).command("implementer", "write", "p", str(tmp_path)).argv
    deny = argv[argv.index("--disallowedTools") + 1:]
    for rule in ("Read(**/.env)", "Edit(**/.env.*)", "Read(**/secrets/**)", "Bash(vercel)", "Bash(vercel *)",
                 "Bash(supabase db push *)", "Bash(gh *)", "Bash(git push *)"):
        assert rule in deny, rule


def test_copilot_calls_deny_protected_commands(tmp_path):
    cfg = load_config(tmp_path)
    argv = get_harness(cfg).command("implementer", "write", "p", str(tmp_path)).argv
    for rule in ("shell(vercel)", "shell(supabase db reset)", "shell(gh)", "shell(git push)"):
        assert f"--deny-tool={rule}" in argv, rule


def test_a_user_list_replaces_the_default(tmp_path):
    cfg = load_config(tmp_path)
    cfg["harness"] = "claude"
    cfg["protect"]["commands"] = ["terraform apply"]
    argv = get_harness(cfg).command("implementer", "write", "p", str(tmp_path)).argv
    assert "Bash(terraform apply *)" in argv and "Bash(vercel *)" not in argv


# ---------------------------------------------------------------- the change scan in the loop
def test_implementer_adding_a_credential_stops_the_run_before_any_commit(h):
    h.scenario(implementer_t1=[step(actions=[write("calc/__init__.py", ""), write("calc/add.py", ADD_WITH_KEY)])])
    o, reason = h.run()
    assert reason == "protected_change"
    assert AWS_KEY not in h.git("log", "-p", "--all")                       # never committed, on any branch
    assert AWS_KEY not in (h.repo / "calc" / "add.py").read_text() if (h.repo / "calc" / "add.py").exists() else True
    p = h.progress()
    assert p["tasks"][0]["status"] == "pending" and p["tasks"][0]["attempts"] == 0
    assert p["protect"][0]["file"] == "calc/add.py" and p["protect"][0]["rule"] == "an AWS access key"
    assert "Way forward:" in p["stop_detail"] and "semipilot resume calc" in p["stop_detail"]
    assert AWS_KEY not in p["stop_detail"] and AWS_KEY not in h.report()
    assert len([c for c in h.calls() if "Implement **only task T1**" in c["prompt"]]) == 1   # no retry


def test_resume_after_a_protected_change_goes_on(h):
    h.scenario(implementer_t1=[step(actions=[write("calc/__init__.py", ""), write("calc/add.py", ADD_WITH_KEY)]),
                               step(actions=[write("calc/__init__.py", ""), write("calc/add.py", ADD_OK)])])
    _, reason = h.run()
    assert reason == "protected_change"
    _, reason = h.resume()
    assert reason == "completed" and h.progress()["protect"] == []


def test_editing_a_secrets_file_stops_the_run(h):
    (h.repo / ".env").write_text("X=1\n")
    h.git("add", "-f", ".env")
    h.git("commit", "-qm", "env (a test project)")
    h.scenario(implementer_t1=[step(actions=[write("calc/__init__.py", ""), write("calc/add.py", ADD_OK),
                                             write(".env", "X=2\n")])])
    _, reason = h.run()
    assert reason == "protected_change"
    assert (h.repo / ".env").read_text() == "X=1\n"
    assert "`.env`" in h.progress()["stop_detail"] and "protect.paths" in h.progress()["stop_detail"]


def test_test_writer_adding_a_credential_stops_before_the_tests_are_locked(hc):
    hc.scenario(test_writer=[step(actions=[write("tests/test_calc.py", TEST_FILE_GOOD + f"# {ANTHROPIC_KEY}\n")])])
    _, reason = hc.run()
    assert reason == "protected_change"
    p = hc.progress()
    assert p["tests_commit"] is None and "the test-writer" in p["stop_detail"]
    assert ANTHROPIC_KEY not in hc.git("log", "-p", "--all")


def test_invalid_pattern_is_refused_at_preflight(hc):
    hc.cfg["protect"]["diff_patterns"] = [{"name": "broken", "regex": "(unclosed"}]
    hc.scenario()
    with pytest.raises(Exception, match="not a valid regular expression"):
        hc.run()


def test_refused_tool_calls_are_reported(tmp_path):
    from conftest import Harness
    hh = Harness(tmp_path, harness="claude")
    denied = {"permission_denials": [{"tool_name": "Bash", "tool_input": {"command": "vercel --prod"}}]}
    hh.scenario(implementer_t1=[step(actions=[write("calc/__init__.py", ""), write("calc/add.py", ADD_OK)],
                                     claude_json=denied)])
    _, reason = hh.run()
    assert reason == "completed"
    p = hh.progress()
    assert p["denials"]["implementer"] == {"calls": 1, "denied": 1, "tools": ["Bash"]}
    assert "implementer: 1 tool call(s) in 1 call(s) refused by the permission rules (Bash)" in hh.report()
    assert "vercel --prod" not in hh.report()                                # what was attempted stays in the call log


def test_check_output_is_kept_and_redacted(hc):
    hc.cfg["checks"].append({"name": "noisy", "cmd": f"echo leaked {AWS_KEY}"})
    hc.scenario()
    _, reason = hc.run()
    assert reason == "completed"
    noisy = next(c for c in hc.progress()["check_results"] if c["name"] == "noisy")
    assert noisy["output"] == "leaked [redacted: an AWS access key]" and noisy["cmd"].startswith("echo")


# ---------------------------------------------------------------- chores
def test_a_chore_with_a_protected_change_fails_and_commits_nothing(hc):
    for path, text in (("calc/__init__.py", ""), ("calc/add.py", "def add(a, b):\n    # FIXME: x\n    return a + b\n"),
                       ("tests/test_calc.py", TEST_FILE_GOOD)):
        (hc.repo / path).parent.mkdir(parents=True, exist_ok=True)
        (hc.repo / path).write_text(text)
    hc.git("add", "-A")
    hc.git("commit", "-qm", "code")
    hc.cfg["chores"]["items"] = [{"name": "fixme", "find": "grep -rn FIXME calc || true", "instruction": "fix it"}]
    hc.scenario(extra={"PILOTINLOOP CHORE": [step(actions=[write("calc/add.py", ADD_WITH_KEY)])]})
    entry = hc.do(lambda: Chore(hc.repo, hc.cfg, sleep_fn=hc.sleeps.append, log_fn=lambda m: None).run())
    assert entry["status"] == "failed" and entry["detail"].startswith("protected change:")
    assert AWS_KEY not in entry["detail"]
    assert AWS_KEY not in hc.git("log", "-p", "--all")
    assert len([c for c in hc.calls() if "PILOTINLOOP CHORE" in c["prompt"]]) == 1   # no second attempt
