"""`ready:` and `environment:` for a change that is built outside a stage."""
import os

import pytest

from semipilot.orchestrator import HaltRun, Loop, PreflightError


def loop(tmp_path, **cfg):
    it = Loop.__new__(Loop)
    it.cfg, it.repo, it.log = cfg, tmp_path, lambda m: None
    return it


def test_the_environment_is_filled_before_the_run(tmp_path, monkeypatch):
    monkeypatch.delenv("SP_TEST_KEY", raising=False)
    it = loop(tmp_path, environment={"from": "echo 'ANON=\"abc\"'", "names": {"SP_TEST_KEY": "ANON"}})
    it.make_ready()
    assert os.environ.pop("SP_TEST_KEY") == "abc"
    assert it.cfg["_ready"]() is True            # it was gone, and is there again: the check is worth another go
    assert it.cfg["_ready"]() is False
    os.environ.pop("SP_TEST_KEY")


def test_what_is_missing_stops_it_before_anything_is_paid_for(tmp_path):
    it = loop(tmp_path, ready=[{"name": "the database runs", "cmd": "false", "fix": "Start it."}])
    with pytest.raises(PreflightError, match="the database runs. Start it."):
        it.make_ready()
    with pytest.raises(HaltRun, match="database"):
        it.settle()


def test_a_stage_keeps_its_own_way_to_ask(tmp_path):
    hook = lambda: True  # noqa: E731
    it = loop(tmp_path, _ready=hook, ready=[{"name": "x", "cmd": "false"}])
    it.make_ready()
    assert it.cfg["_ready"] is hook
