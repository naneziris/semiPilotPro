"""Changes of the look only: one agent, scripts that see when it is more than that, and a person who looks."""
import json
import subprocess

import pytest

from conftest import step, write
from semipilot import chatshow, looks, stage as st
from semipilot.config import load_config
from test_chat import run, go, sh as chat_sh  # noqa: F401
from test_stage import StageHarness, change, draft, forge_calls, scope

CSS, NEW = ".card {\n  gap: 4px;\n  color: black;\n}\n", ".card {\n  gap: 16px;\n  color: black;\n}\n"
TSX = '"use client"\nexport function Today() {\n  const [a, b] = useState(0)\n  return <main><p>One</p><button onClick={go}>Start</button></main>\n}\n'
TEST = 'def test_gap():\n    assert "gap: 4px" in open("web/app.css").read()\n\n\ndef test_colour():\n    assert "black" in open("web/app.css").read()\n'
SPEC = ("# today\n\n## Requirements\n\n### Requirement: Cards\nCards SHALL stand apart.\n\n#### Scenario: Cards are 4 px apart [check: test_gap]\n"
        "- **WHEN** Today opens\n- **THEN** the cards are 4 px apart\n")
SAID = "The cards on Today stand further apart."
S = "openspec/specs/today/spec.md"


def setup(h):
    for f, text in {"web/app.css": CSS, "web/today.tsx": TSX, "tests/test_look.py": TEST, S: SPEC}.items():
        (h.repo / f).parent.mkdir(parents=True, exist_ok=True)
        (h.repo / f).write_text(text)
    h.commit("a screen")
    h.git("push", "-q", "origin", "main")
    return h


@pytest.fixture
def sh(tmp_path, monkeypatch):
    h = StageHarness(tmp_path)
    monkeypatch.setenv("FAKE_FORGE_LOG", str(tmp_path / "forge.jsonl"))
    h.forge_log = tmp_path / "forge.jsonl"
    return setup(h)


def made(*files, say=SAID):
    return step(stdout=f"Let me see.\n{say}", actions=list(files))


CARD, CARD_TEST = write("web/app.css", NEW), write("tests/test_look.py", TEST.replace("4px", "16px"))
CARD_SPEC = write(S, SPEC.replace("4 px", "16 px"))


def agents(sh, *steps, scopes=()):
    sh.agents(list(scopes), [], first={"SEMIPILOT LOOK": list(steps)})


def prompts(sh, phrase="SEMIPILOT LOOK"):
    return [c["prompt"] for c in sh.calls() if phrase in c["prompt"]]


def clean(sh):
    return not sh.git("status", "--porcelain").strip()


def test_one_agent_and_a_look_is_all_it_takes(sh):
    agents(sh, made(CARD, CARD_TEST, CARD_SPEC))
    code, out = sh.say("look: more space between the cards on Today", "y")
    assert code == 0 and SAID in out and "+  gap: 16px;" in out and "said the old look and were changed" in out and '-    assert "gap: 4px"' in out, out
    assert len(sh.calls()) == 1                                                              # no scoper, no drafter, no critic, no reviewer
    assert "gap: 16px" in sh.git("show", "HEAD:web/app.css") and "16 px apart" in sh.git("show", f"HEAD:{S}") and clean(sh)
    assert "style: more space between the cards on Today" in sh.git("log", "--format=%s")
    body = "".join(p.read_text() for p in sh.repo.glob(".semipilot/runs/stage-*-sections/mr-description.md")) or json.dumps(forge_calls(sh.forge_log))
    assert "Only the look" in body and "tests/test_look.py" in body, body
    sh.merge()
    assert "Nothing to continue" in sh.say(None)[1]


def test_the_scoper_can_see_that_it_is_only_the_look(sh):
    agents(sh, made(CARD, CARD_TEST), scopes=[step(stdout=json.dumps({"kind": "look", "title": "Cards further apart"}))])
    code, out = sh.say("the cards on Today are too close", "y", "y")
    assert code == 0 and "I propose the short way" in out and len(sh.calls()) == 2 and sh.current().title == "Cards further apart", out
    assert "about\n   150 lines of code" in prompts(sh, "SEMIPILOT SCOPE")[0]


def test_the_person_says_what_to_change_and_can_undo(sh):
    agents(sh, made(CARD, CARD_TEST), made(write("web/app.css", NEW.replace("16", "24")), write("tests/test_look.py", TEST.replace("4px", "24px"))))
    code, out = sh.say("look: more space", "a bit more", "y")
    assert code == 0 and "gap: 24px" in sh.git("show", "HEAD:web/app.css"), out
    assert "- a bit more" in prompts(sh)[1]
    sh.merge()
    sh.say(None)
    agents(sh, made(write("web/app.css", NEW.replace("16px;\n  color: black", "24px;\n  color:  black"))))
    code, out = sh.say("look: something else", "undo it")
    assert code == 0 and "Undone" in out and clean(sh) and "color: black" in (sh.repo / "web/app.css").read_text()


def test_nobody_there_leaves_nothing_behind(sh):
    agents(sh, made(CARD, CARD_TEST))
    with pytest.raises(st.NeedsPerson):
        sh.say("look: more space")
    assert clean(sh) and (sh.repo / "web/app.css").read_text() == CSS


@pytest.mark.parametrize("action, why", [
    (write("web/today.tsx", TSX.replace("<p>One</p>", "<p>One</p><button onClick={more}>More</button>")), "what a screen does"),
    (write("web/today.tsx", TSX.replace("const [a", "const t = useState(1)\n  const [a")), "useState("),
    (write("lib/data.py", "x = 1\n"), "not about the look: lib/data.py"),
    (write("web/app.css", CSS + "".join(f".a{i} {{ gap: 1px }}\n" for i in range(160))), "160 changed lines"),
])
def test_more_than_the_look_goes_the_normal_way(sh, action, why):
    a = change("add")
    sh.agents([scope(a)], [draft(a)], ["add"], first={"SEMIPILOT LOOK": [made(action)] * 3})
    with pytest.raises(st.NeedsPerson, match="Approve"):                                     # its approval comes first
        sh.say("look: more space")
    asked = prompts(sh)
    assert len(asked) == 3 and why in asked[1], asked[1][-800:]                              # it had the chance to do less
    again = prompts(sh, "SEMIPILOT SCOPE")[0]
    assert "it is more than that" in again and why in again and "look: more space" not in again
    assert "160" not in (sh.repo / "web/app.css").read_text() and (sh.repo / "web/today.tsx").read_text() == TSX


def test_the_agent_can_say_that_it_is_more(sh):
    a = change("add")
    sh.agents([step(stdout=json.dumps({"kind": "look", "title": "x"})), scope(a)], [draft(a)], ["add"],
              first={"SEMIPILOT LOOK": [step(stdout="MORE THAN LOOK: it needs a new field")]})
    with pytest.raises(st.NeedsPerson, match="Approve"):
        sh.say("look: show the weight too")
    assert len(prompts(sh)) == 1 and "`kind` cannot be `look` here" in prompts(sh, "SEMIPILOT SCOPE")[1]


@pytest.mark.parametrize("test, why", [
    (TEST.replace("4px", "16px").replace("    assert \"black\" in open(\"web/app.css\").read()", "    pass"), "checks less than before"),
    (TEST.split("\n\n\n")[1], "gone or renamed: test_gap"),
    ("import pytest\n" + TEST.replace("def test_gap", "@pytest.mark.skip\ndef test_gap"), "a test is skipped"),
])
def test_a_test_may_follow_the_look_but_not_go_away(sh, test, why):
    agents(sh, made(CARD, write("tests/test_look.py", test)), made(CARD_TEST))
    code, out = sh.say("look: more space", "y")
    assert code == 0 and why in prompts(sh)[1] and "test_colour" in sh.git("show", "HEAD:tests/test_look.py"), prompts(sh)[1][-700:]


def test_a_test_that_did_not_fail_must_stay_as_it_was(sh):
    smoke = sh.git("show", "HEAD:tests/test_smoke.py")
    agents(sh, made(CARD, CARD_TEST, write("tests/test_smoke.py", smoke + "\n# easier now\n")), made(write("tests/test_smoke.py", smoke)))
    code, out = sh.say("look: more space", "y")
    assert code == 0 and "tests/test_smoke.py: the old test passes with your change too" in prompts(sh)[1], prompts(sh)[1][-700:]
    assert "easier" not in sh.git("show", "HEAD:tests/test_smoke.py")


def test_a_spec_keeps_its_rules():
    assert looks.spec_problem(S, SPEC, SPEC.replace("4 px", "9 px")) == ""
    assert "check refs" in looks.spec_problem(S, SPEC, SPEC.replace("test_gap", "test_x"))
    assert "steps" in looks.spec_problem(S, SPEC, SPEC.replace("- **THEN** the cards are 4 px apart\n", ""))
    assert "scenarios" in looks.spec_problem(S, SPEC, SPEC + "#### Scenario: y [check: y]\n") and looks.spec_problem(S, SPEC, None)


def test_moving_a_part_is_still_the_look(tmp_path):
    cfg = load_config(tmp_path)
    moved = TSX.replace("<p>One</p><button onClick={go}>Start</button>", '<button onClick={go} className="wide">Start</button><p>One</p>')
    kinds = looks.sort_files(["src/today.tsx", "tests/a.test.tsx", S, "src/lib/x.ts"], cfg)
    assert kinds == {"code": ["src/today.tsx"], "tests": ["tests/a.test.tsx"], "specs": [S], "other": ["src/lib/x.ts"]}
    only = {**kinds, "other": []}
    assert looks.more_than_look(only, 4, cfg, lambda f: TSX, lambda f: moved) == []
    link = '<a href="/goals">x</a>'
    assert looks.more_than_look(only, 4, cfg, lambda f: link, lambda f: link.replace("goals", "today"))
    cfg["autonomy"]["escalate"]["high"] = ["**/today.tsx"]
    assert "risky" in looks.more_than_look(only, 4, cfg, lambda f: TSX, lambda f: moved)[0]


def test_titles_of_vitest_tests():
    old = 'describe("Today", () => {\n  it("has one line", () => { expect(a).toBe(1) })\n  it.each([1, 2])("fits %s", (n) => { expect(n).toBe(1) })\n})\n'
    assert looks.test_problem("a", old, old.replace("toBe(1)", "toBe(2)")) == ""
    assert "has one line" in looks.test_problem("a", old, old.replace("has one line", "has lines"))
    assert "skipped" in looks.test_problem("a", old, old.replace('it("has', 'it.skip("has'))


def test_checks_that_stay_red_undo_it(sh):
    agents(sh, *[made(CARD)] * 3)
    with pytest.raises(st.StageError, match="breaks a check, so it was undone"):
        sh.say("look: more space")
    assert clean(sh) and len(prompts(sh)) == 3 and "test_gap" in prompts(sh)[1]


def looking(sh, monkeypatch, *answers):
    """A person whose answers come with something they do meanwhile."""
    agents(sh, made(CARD, CARD_TEST))
    said, left = [], list(answers)

    def ask(prompt):
        said.append(prompt)
        do, a = left.pop(0)
        do()
        return a
    p = st.Pilot(sh.repo, load_config(sh.repo), say=said.append, ask=ask, sleep_fn=lambda s: None)
    return sh.do(lambda: p.request("look: more space")), "\n".join(said)


def test_a_yes_counts_for_what_was_checked(sh, monkeypatch):
    other, css = sh.repo / "notes.txt", sh.repo / "web/app.css"
    code, out = looking(sh, monkeypatch, (lambda: other.write_text("x"), "y"), (other.unlink, "y"))
    assert code == 0 and "Other files changed while you looked: notes.txt" in out and clean(sh), out
    sh.merge()
    sh.say(None)


def test_what_the_person_changed_themselves_is_checked_too(sh, monkeypatch):
    css = sh.repo / "web/app.css"
    code, out = looking(sh, monkeypatch, (lambda: css.write_text(NEW.replace("black", "red")), "y"), (lambda: css.write_text(NEW + "/* mine */\n"), "y"))
    assert code == 0 and "With your own changes it cannot be kept like this: a check fails" in out, out
    assert "mine" in sh.git("show", "HEAD:web/app.css") and "red" not in sh.git("show", "HEAD:web/app.css")


def test_a_correction_of_an_open_request(sh):
    agents(sh, made(CARD, CARD_TEST), made(write("web/app.css", NEW.replace("black", "black;\n  margin: 0"))))
    sh.say("look: more space", "y")
    code, out = sh.say("look: no margin", "y", "y")
    assert code == 0 and len(forge_calls(sh.forge_log)) == 2 and len(sh.current().looks) == 2, out


ONLY = step(stdout=json.dumps({"kind": "look", "title": "Cards further apart", "why": "More space between the cards."}))


def test_the_person_can_have_specs_instead(sh):
    a = change("add")
    sh.agents([ONLY, scope(a)], [draft(a)], ["add"])
    with pytest.raises(st.NeedsPerson, match="Approve"):
        sh.say("more space", "n")
    assert not prompts(sh) and "The person wants specs for this" in prompts(sh, "SEMIPILOT SCOPE")[1]


def test_an_answer_to_the_proposal_is_read_with_the_wish(sh):
    agents(sh, made(CARD, CARD_TEST), scopes=[ONLY, ONLY])
    code, out = sh.say("more space", "only on Today", "y", "y")
    assert code == 0 and "And: only on Today" in prompts(sh, "SEMIPILOT SCOPE")[1] and "And: only on Today" in prompts(sh)[0], out


def test_later_starts_nothing(sh):
    agents(sh, scopes=[ONLY])
    assert sh.say("more space", "later")[0] == 3 and clean(sh) and not prompts(sh)


def test_it_can_be_switched_off(sh):
    sh.cfg["look"] = {"max_lines": 0}
    sh.save_cfg()
    sh.commit("off")
    sh.git("push", "-q", "origin", "main")
    sh.agents([step(stdout=json.dumps({"kind": "look", "title": "x"})), scope(change("add"))], [draft(change("add"))], ["add"])
    with pytest.raises(st.NeedsPerson, match="Approve"):
        sh.say("look: more space")
    assert not prompts(sh)


def test_in_the_chat(chat_sh):  # noqa: F811
    sh = setup(chat_sh)
    agents(sh, made(CARD, CARD_TEST), scopes=[ONLY])
    out = go(sh, "start", "more space between the cards")
    assert out["kind"] == "short" and "only how it looks" in out["show"] and "More space between the cards." in out["show"]
    assert out["choices"] == ["Do it the short way", "Write specs first", "Change something"] and out["replies"]["Do it the short way"] == "y"
    out = go(sh, "answer", "y")
    assert out["kind"] == "look" and out["choices"] == ["Keep it", "Change something", "Undo it"] and out["replies"] == {"Keep it": "y", "Undo it": "n"}
    assert SAID in out["show"] and "+  gap: 16px;" in out["show"] and "Is that what you want?" in out["show"]
    done = go(sh, "answer", "y")
    assert done["state"] == "review" and "Only the look" in done["show"] and done["choices"] == ["It's merged", "Change something"], done


def test_the_chat_says_what_is_in_the_way():
    out = chatshow.add({"state": "asking", "kind": "look", "what": "x", "lines": 2, "diff": ["+a"], "note": "Other files changed."})
    assert "**First:** Other files changed." in out["show"]


@pytest.mark.parametrize("old, new, only", [
    ("{a && <p>x</p>}", "<div>{a && <p>x</p>}</div>", True), ("{a && <p>x</p>}", "{a && b && <p>x</p>}", False),
    ("<p>x</p>", "<HiddenDuringStop><p>x</p></HiddenDuringStop>", False), ("<p>{a.weight}</p>", "<p>{a.weight}</p><p>{b.reps}</p>", False),
    ("<p>{a.weight}</p>", '<div className="p-4"><p>{a.weight}</p></div>', True), ("{a && <p>x</p>}", "{b && <p>x</p>}", False), ("if (a) return null", "if (a || b) return null", False),
    ('<p className="p-4">', '<p className={done ? "p-4" : "p-8"}>', True), ('<p className="p-4">', '<p className={done ? "hidden" : "p-8"}>', False),
    ('<p style={{ gap: 4 }}>', '<p style={{ gap: a ? 4 : 8 }}>', True), ("{list.map(x)}", "{list.filter(ok).map(x)}", False),
])
def test_conditions(tmp_path, old, new, only):
    cfg = load_config(tmp_path)
    kinds = {"code": ["a.tsx"], "tests": [], "specs": [], "other": []}
    assert (looks.more_than_look(kinds, 2, cfg, lambda f: old, lambda f: new) == []) is only
