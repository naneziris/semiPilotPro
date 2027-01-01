"""The live line: which agent is working, on what, with which model, for how long.

An agent call can take many quiet minutes. Without a sign of life people think it is stuck and stop it, and pay for the
same work twice. So while one runs, the terminal shows one line that is rewritten every second:

      reviewing the specs · critic · opus · 1m 40s (stopped at 20m) · $2.62 so far

and, when it is done, one line that stays:

      ✓ reviewing the specs · critic · opus · 3m 12s · $0.36

Only on a terminal. In a pipe, a log file or an agent's shell nothing is printed, so output that is read later or paid
for per token stays as short as it was. Showing it must never fail a call: every write is guarded.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import threading
import time
from typing import Optional, TextIO

# role -> (what it does, what the person calls it)
DOING = {
    "scoper": ("reading the project", "scoper"),
    "drafter": ("writing the specs", "drafter"),
    "gate-critic": ("reviewing the specs", "critic"),
    "planner": ("planning", "planner"),
    "plan-critic": ("checking the plan", "plan critic"),
    "plan-fidelity-critic": ("checking the plan against the specs", "fidelity critic"),
    "test-writer": ("writing the tests", "test writer"),
    "test-fixer": ("repairing the tests", "test fixer"),
    "implementer": ("writing the code", "implementer"),
    "builder": ("writing the tests and the code", "builder"),
    "reviewer": ("reviewing the code", "reviewer"),
    "chore": ("doing a chore", "chore"),
}

_lock = threading.Lock()
_shown: Optional["Activity"] = None   # one line at a time: calls side by side (evals) show the first
on_change = None                      # called with what runs now, and with "" when it is over (chat.py)
outlook = None                        # asked once per call for a few words about when the person is needed (forecast.py)
_spent = 0.0                          # what this process's calls cost so far, as far as the CLI reports it


def spent(cost: Optional[float] = None) -> float:
    """Add the cost of a finished call; returns the total so far."""
    global _spent
    with _lock:
        if isinstance(cost, (int, float)):
            _spent += float(cost)
        return _spent


def clock(seconds: float) -> str:
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m {s % 60:02d}s"
    return f"{s // 3600}h {s % 3600 // 60:02d}m"


def limit(seconds: float) -> str:
    return f"{int(seconds) // 60}m" if seconds >= 60 else f"{int(seconds)}s"


def describe(role: str, label: str = "", model: str = "") -> str:
    """`writing the code · implementer · sonnet · T2, attempt 1`"""
    what, name = DOING.get(role, (role, ""))
    task = re.match(r"(T\d+)-(?:attempt(\d+)|testfix)", label or "")
    at = "" if not task else task.group(1) + (f", attempt {task.group(2)}" if task.group(2) else "")
    return " · ".join(x for x in (what, name, model, at) if x)


class Activity:
    """`with Activity("…") as a:` shows the line while the block runs. `a.done("✓")` leaves a line behind."""

    def __init__(self, text: str, stop_after: Optional[float] = None, stream: Optional[TextIO] = None, every: float = 1.0):
        self.text, self.stop_after, self.every = text, stop_after, every
        self.out = stream if stream is not None else sys.stdout
        self.t0 = time.monotonic()
        self.ahead = ""
        self._end = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # --------------------------------------------------------------- the two lines
    def line(self) -> str:
        total = spent()
        return (f"  {self.text} · {clock(time.monotonic() - self.t0)}"
                + (f" (stopped at {limit(self.stop_after)})" if self.stop_after else "")
                + (f" · ${total:.2f} so far" if total else "") + (f" · {self.ahead}" if self.ahead else ""))

    def done(self, mark: str = "✓", cost: Optional[float] = None, note: str = "") -> None:
        """Stop the live line and leave what happened."""
        if self._close():
            self._write("  " + " · ".join(x for x in (f"{mark} {self.text}", clock(time.monotonic() - self.t0),
                                                      f"${cost:.2f}" if cost else "", note) if x) + "\n")

    # --------------------------------------------------------------- showing it
    def __enter__(self) -> "Activity":
        global _shown
        self._tell(self.text)
        try:
            tty = self.out.isatty() and os.environ.get("TERM") != "dumb"
        except Exception:  # noqa: BLE001 — a closed or odd stdout
            tty = False
        with _lock:
            if not tty or _shown is not None:
                return self
            _shown = self
        if outlook is not None:
            try:
                self.ahead = outlook(self.text) or ""
            except Exception:  # noqa: BLE001
                pass
        self._thread = threading.Thread(target=self._run, name="semipilot-activity", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._close()
        self._tell("")

    @staticmethod
    def _tell(text: str) -> None:
        if on_change is not None:
            try:
                on_change(text)
            except Exception:  # noqa: BLE001 — showing it must never fail a call
                pass

    def _run(self) -> None:
        while True:
            width = shutil.get_terminal_size((100, 24)).columns
            text = self.line()
            self._write("\r\x1b[2K" + (text if len(text) < width else text[:max(1, width - 2)] + "…"))
            if self._end.wait(self.every):
                return

    def _close(self) -> bool:
        """End the live line and clear it. True when this one was shown and is closed now."""
        global _shown
        if self._thread is None:
            return False
        self._end.set()
        self._thread.join(timeout=2)
        self._thread = None
        self._write("\r\x1b[2K")
        with _lock:
            _shown = None
        return True

    def _write(self, text: str) -> None:
        try:
            self.out.write(text)
            self.out.flush()
        except Exception:  # noqa: BLE001 — e.g. an output that cannot encode "·"
            pass
