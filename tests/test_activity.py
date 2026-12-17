"""The live line: shown in a terminal, silent everywhere else, gone when the call ends."""
import io
import re
import threading
import time

import pytest

from semipilot import activity
from semipilot.activity import Activity, clock, describe


class Terminal(io.StringIO):
    def isatty(self):
        return True


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(activity, "_spent", 0.0)
    monkeypatch.setattr(activity, "_shown", None)
    monkeypatch.setenv("TERM", "xterm")
    monkeypatch.setenv("COLUMNS", "160")


def on_screen(text):
    """What is left on the screen: a line that was cleared is gone."""
    return [re.split(r"\r\x1b\[2K", l)[-1] for l in text.split("\n")]


def test_words():
    assert describe("gate-critic", "gate-critic", "opus") == "reviewing the specs · critic · opus"
    assert describe("implementer", "T2-attempt3", "sonnet") == "writing the code · implementer · sonnet · T2, attempt 3"
    assert describe("test-fixer", "T1-testfix") == "repairing the tests · test fixer · T1"
    assert describe("something-new", "x") == "something-new"
    assert [clock(x) for x in (4, 100, 3720)] == ["4s", "1m 40s", "1h 02m"]


def test_it_ticks_and_leaves_one_line():
    out = Terminal()
    activity.spent(2.26)
    with Activity("reviewing the specs · critic · opus", 1200, stream=out, every=0.01) as a:
        time.sleep(0.08)
        activity.spent(0.36)
        a.done("✓", 0.36)
    text = out.getvalue()
    assert text.count("reviewing the specs") >= 3 and "(stopped at 20m) · $2.26 so far" in text
    assert on_screen(text) == ["  ✓ reviewing the specs · critic · opus · 0s · $0.36", ""]


def test_ctrl_c_clears_the_line_and_ends_the_thread():
    out = Terminal()
    with pytest.raises(KeyboardInterrupt):
        with Activity("x", stream=out, every=0.01):
            time.sleep(0.03)
            raise KeyboardInterrupt
    assert on_screen(out.getvalue()) == [""]
    assert not [t for t in threading.enumerate() if t.name == "semipilot-activity"]
    assert activity._shown is None


def test_nothing_outside_a_terminal(monkeypatch):
    for out in (io.StringIO(), Terminal()):
        if out.isatty():
            monkeypatch.setenv("TERM", "dumb")
        with Activity("x", stream=out, every=0.01) as a:
            time.sleep(0.03)
            a.done()
        assert out.getvalue() == ""


def test_only_one_line_at_a_time():
    one, two = Terminal(), Terminal()
    with Activity("first", stream=one, every=0.01):
        with Activity("second", stream=two, every=0.01) as b:
            b.done()
        assert activity._shown is not None
    assert two.getvalue() == "" and "first" in one.getvalue()


def test_a_narrow_terminal_gets_a_cut_line(monkeypatch):
    monkeypatch.setenv("COLUMNS", "30")
    out = Terminal()
    with Activity("a very long description of what the agent does", stream=out, every=0.01):
        time.sleep(0.02)
    assert all(len(l) < 30 for l in out.getvalue().split("\r\x1b[2K"))


def test_a_broken_output_never_fails_the_call():
    class Broken(Terminal):
        def write(self, s):
            raise UnicodeEncodeError("ascii", s, 0, 1, "no")
    with Activity("x", stream=Broken(), every=0.01) as a:
        a.done()
