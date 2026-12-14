"""0.6: reasoning effort per role, the model preset, and the escalated model/effort of a task's last attempt."""
import copy

import pytest

from semipilot.config import load_defaults
from semipilot.harness import get_harness, step_up


def cfg_for(harness, **over):
    cfg = load_defaults()
    cfg["harness"] = harness
    for k, v in over.items():
        cfg[k] = v
    return cfg


def argv(h, role, profile="write"):
    return h.command(role, profile, "do it", "/tmp/sp-test-logs").argv


def flag(av, name):
    return av[av.index(name) + 1] if name in av else None


@pytest.mark.parametrize("name", ["copilot", "claude"])
def test_auto_effort_follows_role_and_tier(name):
    h = get_harness(cfg_for(name))
    h.tier = "low"
    assert flag(argv(h, "planner", "read"), "--effort") == "high"
    assert flag(argv(h, "implementer"), "--effort") == "medium"
    h.tier = "high"
    assert flag(argv(h, "planner", "read"), "--effort") == "xhigh"
    assert flag(argv(h, "implementer"), "--effort") == "high"
    assert "--effort" not in argv(h, "health", "none")  # health: null


def test_effort_flag_null_passes_nothing():
    cfg = cfg_for("copilot")
    cfg["harnesses"]["copilot"]["effort_flag"] = None
    assert "--effort" not in argv(get_harness(cfg), "implementer")


def test_explicit_effort_and_bad_value():
    cfg = cfg_for("claude")
    cfg["effort"]["implementer"] = "low"
    assert flag(argv(get_harness(cfg), "implementer"), "--effort") == "low"
    cfg["effort"]["implementer"] = "huge"
    with pytest.raises(ValueError):
        argv(get_harness(cfg), "implementer")


def test_model_preset_auto_on_claude_only():
    h = get_harness(cfg_for("claude"))
    assert flag(argv(h, "planner", "read"), "--model") == "opus"
    assert flag(argv(h, "implementer"), "--model") == "sonnet"
    assert "--model" not in argv(get_harness(cfg_for("copilot")), "implementer")  # Copilot: the CLI's default
    none = cfg_for("claude", model_preset="none")
    assert "--model" not in argv(get_harness(none), "implementer")


def test_explicit_model_beats_preset():
    cfg = cfg_for("claude")
    cfg["models"]["implementer"] = "claude-sonnet-5-5"
    assert flag(argv(get_harness(cfg), "implementer"), "--model") == "claude-sonnet-5-5"


def test_escalated_attempt_uses_the_planner_model_and_more_effort():
    h = get_harness(cfg_for("claude"))
    h.tier = "low"
    h.escalated = True
    av = argv(h, "implementer")
    assert flag(av, "--model") == "opus" and flag(av, "--effort") == "high"
    cfg = cfg_for("copilot")
    cfg["models"]["planner"] = "gpt-strong"
    cfg["models"]["implementer"] = "gpt-mini"
    cfg["escalate_on_retry"] = dict(cfg["escalate_on_retry"], effort="max")
    h = get_harness(cfg)
    h.escalated = True
    av = argv(h, "implementer")
    assert flag(av, "--model") == "gpt-strong" and flag(av, "--effort") == "max"
    h.escalated = False
    assert flag(argv(h, "implementer"), "--model") == "gpt-mini"


def test_step_up():
    assert step_up("low") == "high"          # never below high
    assert step_up("high") == "xhigh"
    assert step_up("max") == "max"


def test_goal_env_lowers_budget_caps(monkeypatch, tmp_path):
    import json
    from semipilot.config import load_config
    monkeypatch.setenv("SEMIPILOT_GOAL", json.dumps({"id": "g", "scope": ["src/**"], "base": "main",
                                                    "budget": {"max_cost_usd": 3.5}}))
    cfg = load_config(tmp_path)
    assert cfg["_goal"] == {"id": "g", "scope": ["src/**"], "base": "main"}
    assert cfg["budget"]["max_cost_usd"] == 3.5
