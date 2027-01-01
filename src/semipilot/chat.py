"""`semipilot chat …` — the same stage, followed from an agent's chat instead of a terminal.

    start "what I want" · go · answer "…" · approve "<title>" · wait · look · stop · drop "<title>" · line

A stage takes minutes to hours and asks a person in between; a chat's shell can do neither. So a process of its own does
the work (the same `Pilot` as in the terminal), and the chat talks to it through two small files in .semipilot/runs/chat/:

    state.json    written by that process: what it is doing, or what it asks (with everything needed to show it)
    answer.json   written by `answer` and `approve`

It is started from a command that returns at once, in a session of its own: closing the chat does not stop it. Every command
prints one JSON object. How to put that in front of a person is the skill's business (skills/semipilot/SKILL.md).

Approving is for the person alone. `answer` refuses a yes to a proposal; `approve` is under a Claude Code `ask` rule
(hooks.py), which prompts in every permission mode, and refuses to run in Claude Code while that rule is missing.
Like `protect`, this is a lock against an eager agent, not against a hostile one.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Optional

from . import activity, copies, forecast
from .config import Layout, load_config
from .stage import YES, Pilot, StageError, _alive, backlog, dismiss, first_line, notify, unfinished

# A worker must not look like a part of the chat it was started from (a nested `claude` may refuse to run).
CHAT_ENV = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SSE_PORT", "CLAUDE_CODE_SESSION_ID")
PROTECTED = ("approve", "drop")  # what only `approve` and `drop` may answer
QUIET = 20  # seconds: a question that comes later than this after the last answer is announced with a notification
POLL = 0.3


def folder(repo: Path) -> Path:
    return Layout(repo).runs / "chat"


def _read(path: Path) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def state(repo: Path) -> dict:
    return _read(folder(repo) / "state.json")


def alive(repo: Path) -> bool:
    """Is a worker at it (or waiting for an answer)?"""
    s = state(repo)
    return bool(s) and not s.get("done") and _is_worker(str(s.get("pid")))


def _is_worker(pid: str) -> bool:
    """Not just any process: after a restart of the computer the number may belong to something else."""
    if not _alive(pid):
        return False
    try:
        out = subprocess.run(["ps", "-o", "stat=,command=", "-p", pid], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return True  # no `ps` here: it is alive, that has to do
    return not out.startswith("Z") and "semipilot" in out


def same(a: str, b: str) -> bool:
    return " ".join(str(a).lower().split()) == " ".join(str(b).lower().split())


# ------------------------------------------------------------------------------- the process that does the work
class Worker:
    def __init__(self, repo: Path, request: str = "", sleep: Callable = time.sleep):
        self.repo, self.dir, self.sleep = Path(repo), folder(repo), sleep
        self.cfg = load_config(repo)
        self.s = {"pid": os.getpid(), "request": request, "asks": 0, "asked": None, "doing": "", "since": time.time(), "said": [],
                  "done": None}
        self.last = time.time()
        self.at = f" (copy {copies.number(repo)})" if copies.is_copy(repo) else ""  # two requests: which one is meant
        self.pilot = Pilot(self.repo, self.cfg, say=self.say, ask=self.ask, live=True)
        (self.dir / "answer.json").unlink(missing_ok=True)
        self.save()

    def save(self) -> None:
        _write(self.dir / "state.json", self.s)

    def say(self, line: str = "") -> None:
        print(line, flush=True)
        if str(line).strip():
            self.s["said"] = (self.s["said"] + [str(line).strip("\n")])[-80:]
            self.save()

    def doing(self, text: str) -> None:
        self.s.update(doing=text, since=time.time())
        self.save()

    def ask(self, prompt: str) -> str:
        """Put the question into the state and wait for its answer, for as long as it takes."""
        q = dict(self.pilot.asking)
        self.s["asks"] += 1
        self.s["asked"] = {**q, "id": self.s["asks"], "prompt": prompt.strip()}
        self.save()
        if time.time() - self.last > QUIET:
            notify(self.cfg, "semiPilot needs you" + self.at, {"approve": "The proposal is ready.", "question": "A question before it goes on.",
                   "ready": f"Not yet: {q.get('name')}."}.get(q["kind"], first_line(prompt, 150)))
        while True:
            a = _read(self.dir / "answer.json")
            if a.get("id") == self.s["asks"] and not (q["kind"] in PROTECTED and a["text"].lower().rstrip(".!") in YES and not a.get("person")):
                break
            self.sleep(POLL)
        (self.dir / "answer.json").unlink(missing_ok=True)
        self.s["asked"], self.last = None, time.time()
        self.save()
        return a["text"]

    def run(self, step: Callable[[Pilot], int]) -> int:
        from .orchestrator import PreflightError
        from .runner import HaltRun
        activity.on_change = self.doing
        why = ""
        try:
            code = step(self.pilot)
        except (StageError, PreflightError, copies.CopyError) as e:
            code, why = 1, str(e)
        except HaltRun as h:
            code, why = 2, (h.detail or h.reason).strip()
        except KeyboardInterrupt:
            code, why = 2, "stopped by you"
        except Exception as e:  # noqa: BLE001 — nobody sees a traceback of this process: it has to say that it ended
            import traceback
            traceback.print_exc()
            code, why = 2, f"semiPilot itself failed ({type(e).__name__}: {e}). Details: {Layout(self.repo).rel(self.dir / 'worker.log')}"
        finally:
            activity.on_change = None
        if why:
            print(why, flush=True)
        self.s.update(done={"code": code, "why": why, "at": time.time()}, asked=None, doing="")
        self.save()
        if code in (1, 2) and why and why != "stopped by you":
            notify(self.cfg, "semiPilot stopped" + self.at, first_line(why, 150))
        return code


def work(repo: Path, action: str) -> int:
    """The entry point of the worker process."""
    req = folder(repo) / "request.txt"
    text = req.read_text(encoding="utf-8") if action in ("start", "new") and req.exists() else ""
    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    w = Worker(repo, text)
    if action == "start":
        return w.run(lambda p: p.request(text))
    if action == "new":
        def begin(p: Pilot) -> int:
            copies.prepare(repo, p.cfg, p.say)
            return p.request(text)
        return w.run(begin)
    if action == "drop":  # the command that started this was the person's yes
        p = w.pilot
        p._ask = lambda prompt: "y"
        return w.run(lambda p: p.drop())
    return w.run(lambda p: p.go_on())


def spawn(repo: Path, action: str, text: str = "") -> None:
    """Start the worker in a session of its own, so it outlives the shell and the chat it was started from."""
    d = folder(repo)
    d.mkdir(parents=True, exist_ok=True)
    (d / "state.json").unlink(missing_ok=True)
    (d / "request.txt").write_text(text, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in CHAT_ENV}
    env["PYTHONPATH"] = os.pathsep.join(x for x in (str(Path(__file__).resolve().parents[1]), env.get("PYTHONPATH")) if x)
    with open(d / "worker.log", "a", encoding="utf-8") as log:
        log.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} {action} {text[:200]}\n")
        log.flush()
        p = subprocess.Popen([sys.executable, "-m", "semipilot", "--repo", str(repo), "chat", "work", action], cwd=repo, env=env,
                             stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    for _ in range(100):
        if state(repo):
            return
        if p.poll() is not None:
            break
        time.sleep(0.1)
    if not state(repo):
        tail = (d / "worker.log").read_text(encoding="utf-8").strip().splitlines()[-5:]
        raise StageError("it did not start:\n" + "\n".join(tail))


# ------------------------------------------------------------------------------- what the chat sees
def progress(repo: Path, p: Pilot) -> dict:
    """Where a build is: every change with its tasks."""
    s = p.s
    if not s:
        return {}
    out = {"title": s.title, "changes": []}
    for c in s.this_round():
        run = p.progress(c["id"]) if c["status"] == "building" else None
        out["changes"].append({"title": c["title"], "status": c["status"], **({"why": c["reason"]} if c.get("reason") else {}),
                               **({"tasks": [{"title": t["title"], "status": t["status"]} for t in run.tasks]} if run and run.tasks else {})})
    out["cost_usd_list_price"] = s.data.get("cost") or 0
    return out


def look(repo: Path) -> dict:
    from . import chatshow
    from .skills_pack import outdated
    return chatshow.warn(chatshow.beside(chatshow.add(_look(repo)), beside(repo)), outdated(repo))


def beside(repo: Path) -> list[dict]:
    """The requests in the project's other copies, in short."""
    out = []
    for n, d in copies.others(repo):
        st, up = state(d), alive(d)
        try:
            s = Pilot(d, load_config(d)).active()
        except Exception:  # noqa: BLE001 — that worker is writing right now
            s = None
        if not up and not s:
            continue
        asked = up and st.get("asked")
        words = {"drafting": "was interrupted", "proposed": "waits for your approval", "open": "waits for your review", "paused": "is paused",
                 "approved": "is approved and not built yet", "building": "was interrupted", "built": "is built, its request is not open yet"}
        out.append({"copy": n, "title": s.title if s and s.title else first_line(st.get("request") or "a new request", 70),
                    "state": "needs an answer from you" if asked else (st.get("doing") or "is being worked on") if up else words.get(s.status, s.status),
                    "needs_person": bool(asked) or not up})
    return out


def free(repo: Path) -> bool:
    """Can a new request start in this copy?"""
    p = Pilot(repo, load_config(repo))
    if alive(repo) or p.git.status_paths():
        return False
    s = p.active()
    return not s or s.status == "open" and any(r and p.is_merged(s, r) for r in (s.base, p.remote_base(s.base)))


def new_request(repo: Path) -> tuple[int, Path]:
    """Where a request goes that should not wait for the one that is open: a copy nobody uses, the project itself first."""
    for n, d in copies.all_(repo):
        if free(d):
            return n, d
    return copies.make(repo, load_config(repo), free)


_COMMAND = re.compile(r'semipilot chat (?!later|evals)\w+(?: "[^"]*")?')


def address(out: dict, n: int) -> dict:
    """Every command this names is for copy `n`."""
    fix = lambda v: _COMMAND.sub(rf"\g<0> --copy {n}", v) if isinstance(v, str) else v  # noqa: E731
    return {"copy": n, **{k: fix(v) if k in ("answer_with", "continue_with", "then", "why") else v for k, v in out.items()}}


def _look(repo: Path) -> dict:
    """Everything about right now, as one object. `state`: asking | working | idle | proposed | paused | review | stopped."""
    st, up = state(repo), alive(repo)
    if up and st.get("asked"):
        a = dict(st["asked"])
        return {"state": "asking", "answer_with": f'semipilot chat approve "{a.get("title")}"' if a["kind"] == "approve" else
                'semipilot chat answer "…"', **a}
    p = Pilot(repo, load_config(repo))
    if up:
        try:
            p.s = p.active()
        except Exception:  # noqa: BLE001 — the worker is writing at this very moment
            p.s = None
        return {"state": "working", "doing": st.get("doing") or "", "for_seconds": int(time.time() - float(st.get("since") or time.time())),
                "said": st.get("said", [])[-3:], **progress(repo, p),
                "ahead": forecast.lines(repo, st.get("doing") or "", st.get("since"))}
    done = st.get("done") or {}
    out = {}
    if done.get("why"):
        out["why"] = done["why"]
    elif st and not done:
        out["why"] = "it was interrupted (the computer restarted, or the process was ended)"
    elif done.get("code"):
        out["said"] = st.get("said", [])[-8:]
    s = p.s = p.active()
    if not s:
        rest = backlog(repo)
        if rest:
            out["next"] = [x["title"] for x in rest]
        if "why" in out:
            return {"state": "stopped", **out, "request": st.get("request") or ""}
        return {"state": "idle", **out, "said": st.get("said", [])[-4:]}
    if s.status == "open":
        return {"state": "review", **out, **p.review_data()}
    kind = {"drafting": "paused", "proposed": "proposed"}.get(s.status, "paused")
    if s.data.get("paused") and s.status == "paused":
        out["why"] = s.data["paused"]
    if any(c.get("tried") for c in s.todo()):
        out.pop("said", None)  # `stuck` says it
    tried = [{"title": c["title"], "why": c["tried"]} for c in s.todo() if c.get("tried")]
    return {"state": kind, **out, **progress(repo, p), **({"stuck": tried} if tried else {}), "continue_with": "semipilot chat go"}


def wait(repo: Path, show: Callable[[str], None], sleep: Callable = time.sleep) -> dict:
    """Until it asks something or is done. Prints nothing meanwhile: the one JSON object at the end is all the chat needs
    (progress lines before it made the chat show those and miss the question)."""
    while True:
        st, up = state(repo), alive(repo)
        if not up or st.get("asked"):
            return look(repo)
        sleep(1)


def reply(repo: Path, text: str, person: bool = False) -> dict:
    """Hand an answer to the waiting worker and see that it arrived."""
    n = state(repo)["asked"]["id"]
    _write(folder(repo) / "answer.json", {"id": n, "text": text, "person": person})
    for _ in range(100):
        st = state(repo)
        if (st.get("asked") or {}).get("id") != n or not alive(repo):
            break
        time.sleep(0.1)
    return look(repo)


def line(repo: Path) -> str:
    """One short line for Claude Code's status line. '' when there is nothing to say."""
    st = state(repo)
    wants = [n for n, d in copies.all_(repo) if state(d).get("asked") and alive(d)]
    if wants:
        return "semiPilot is waiting for you" + (f" (copy {wants[0]})" if wants[0] != copies.number(repo) else "")
    if not alive(repo):
        other = next((d for _, d in copies.others(repo) if alive(d)), None)
        return line(other) if other else ""
    at = ""
    for f in sorted(Layout(repo).runs.glob("stage-*.json"), key=lambda f: f.stat().st_mtime)[-1:]:
        c = next((c for c in _read(f).get("changes", []) if c.get("status") == "building"), None)
        tasks = _read(Layout(repo).progress(c["id"])).get("tasks", []) if c else []
        if tasks:
            at = f"{sum(t['status'] == 'done' for t in tasks)} of {len(tasks)} tasks · "
    since, doing = float(st.get("since") or time.time()), (st.get("doing") or "working").split(" · ")[0]
    when = forecast.short(repo, st.get("doing") or "", since)
    full = [f"semiPilot: {at}{doing}", activity.clock(time.time() - since), when]
    for parts in (full, [full[0], when], [f"semiPilot: {at.rstrip(' ·')}" if at else "semiPilot", when]):  # when is what stays, if there is one
        out = " · ".join(x for x in parts if x)
        if len(out) <= 100:
            break
    return out[:100]


class Refused(Exception):
    pass


def command(repo: Path, cmd: str, text: str, show: Callable[[str], None], home: Optional[Path] = None) -> Optional[dict]:
    """One `semipilot chat` command. Raises Refused with what to do instead. `home`: the folder the chat is in, when `repo` is
    another copy of that project."""
    from . import hooks
    up, asked = alive(repo), state(repo).get("asked") or {}
    text = text.strip()
    if cmd in ("approve", "drop") and os.environ.get("CLAUDECODE") and not hooks.asks_first(home or repo):
        raise Refused("Claude Code would not ask the person before this. Run `semipilot hooks`, then start Claude Code again.")
    if cmd == "look":
        return look(repo)
    if cmd == "later":  # free: what is on the list, and taking something off it
        if text.lower().startswith("drop "):
            title = text[5:].strip().strip('"')
            if not dismiss(repo, title):
                raise Refused(f"{title!r} is not on the list. `semipilot chat later` shows it")
        from . import chatshow
        return chatshow.add({"state": "later", "items": backlog(repo)})
    if cmd == "evals":  # free: what each part cost, and what can be measured at what price
        from . import experiments
        adv = experiments.advice(repo, load_config(repo))
        return {"state": "evals", "tell_the_person": "Show `show` to the person now, as it is. Then say which experiment you would "
                "run first and why, and that starting one is `semipilot eval <name>` (Claude Code asks them first).",
                "show": "\n".join(experiments.lines(adv)), **adv}
    if cmd == "wait":
        return wait(repo, show)
    if cmd == "new":
        if not text:
            raise Refused('say what: semipilot chat new "what the person wants"')
        n, d = new_request(repo)
        spawn(d, "new", text)
        out = {"state": "working", "then": "run `semipilot chat wait` in the background", "folder": str(d)}
        return address(out, n) if d != Path(repo).resolve() else out
    if cmd in ("start", "go"):
        if up:
            raise Refused(("It waits for an answer first: `semipilot chat look` shows the question." if asked else
                           "It is working already. `semipilot chat look` shows on what.")
                          + (' For another request beside it: semipilot chat new "…"' if cmd == "start" else ""))
        if cmd == "start" and not text:
            raise Refused('say what: semipilot chat start "what the person wants"')
        spawn(repo, cmd, text)
        return {"state": "working", "then": "run `semipilot chat wait` in the background"}
    if cmd == "stop":
        if not up:
            raise Refused("nothing is running")
        os.kill(int(state(repo)["pid"]), signal.SIGTERM)
        for _ in range(150):
            if not alive(repo):
                break
            time.sleep(0.1)
        return look(repo)
    if cmd == "answer":
        if not (up and asked):
            raise Refused("nothing is asked right now. `semipilot chat look` shows where things stand.")
        low = text.lower().rstrip(".!")
        if not text:
            raise Refused("an answer needs words")
        if asked["kind"] in PROTECTED and low in YES:
            raise Refused(f'only the person approves: semipilot chat approve "{asked.get("title")}"')
        if asked["kind"] in ("approve", "objection") and low == "drop":
            raise Refused(f'only the person throws work away: semipilot chat drop "{asked.get("title")}"')
        return reply(repo, text)
    if cmd == "approve":
        if not (up and asked.get("kind") == "approve"):
            raise Refused("no proposal is waiting. `semipilot chat go` shows it again if there is one.")
        if not same(text, asked["title"]):
            raise Refused(f'name what is approved: semipilot chat approve "{asked["title"]}"')
        return reply(repo, "y", person=True)
    if cmd == "drop":
        s = Pilot(repo, load_config(repo)).active()
        if not s:
            raise Refused("there is nothing to throw away")
        if not same(text, s.title):
            raise Refused(f'name what is thrown away: semipilot chat drop "{s.title}"')
        if up and asked.get("kind") in ("approve", "objection"):
            return reply(repo, "drop", person=True)
        if up:
            raise Refused("stop it first: `semipilot chat stop`")
        spawn(repo, "drop")
        return wait(repo, show)
    raise Refused(f"unknown: {cmd}")
