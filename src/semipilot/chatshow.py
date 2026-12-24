"""What the chat shows, written here and not by the chat's model: it summarised a proposal into one line and once did not
show a question at all. Every `semipilot chat` result gets `show` (Markdown, to be shown as it is), `choices` (what the
person can pick; they can always type something else) and `tell_the_person` (what the chat has to do with it)."""
from __future__ import annotations


def _money(cost, minutes) -> str:
    parts = []
    if minutes is not None:
        parts.append(f"{float(minutes):.0f} min" if float(minutes) >= 1 else "under a minute")
    if cost:
        parts.append(f"${float(cost):.2f} at list prices (on a Claude subscription that is usage, not a bill)")
    return ", ".join(parts)


def _bullets(items) -> list[str]:
    return [f"- {x}" for x in items if x]


def question(o: dict) -> tuple[list[str], list[str]]:
    head = f"**Question {o.get('n', 1)} of {o.get('of', 1)}:** " if int(o.get("of") or 1) > 1 else "**Question:** "
    L = [head + str(o.get("question") or "")]
    choices = []
    for x in o.get("options") or []:
        mark = " (suggested)" if x["label"] == o.get("suggestion") else ""
        L.append(f"- **{x['label']}**{mark}: {x.get('why') or ''}".rstrip(": "))
        choices.append(x["label"])
    if not choices and o.get("suggestion"):
        L.append(f"Suggested: **{o['suggestion']}**")
        choices.append(str(o["suggestion"]))
    L.append("Or type your own answer.")
    return L, choices


def proposal(o: dict) -> tuple[list[str], list[str]]:
    ch = o.get("changes") or []
    tasks = sum(len(c.get("tasks") or []) for c in ch)
    risks = [c for c in ch if c.get("risk") in ("medium", "high")]
    L = [f"## {o.get('title')}" + (" (corrected)" if o.get("correction") else ""), "", str(o.get("why") or ""), ""]
    for c in ch:
        if len(ch) > 1:
            L.append(f"### {c['title']}")
        if c.get("what"):
            L += [c["what"], ""]
        if c.get("objection"):
            L += [f"**The reviewer still objects:** {c['objection']}", ""]
        if c.get("many_scenarios"):
            L += [f"**Long specs:** {c['many_scenarios']}", ""]
        if c.get("true_when_done"):
            L += ["**When it is done:**"] + _bullets(c["true_when_done"]) + [""]
        if c.get("tasks"):
            L += ["**The plan (tasks.md):**"] + _bullets(c["tasks"]) + [""]
    notes = [n for c in ch for n in c.get("reviewer_notes") or []]
    if notes:
        L += ["**The reviewer wants you to know:**"] + _bullets(notes) + [""]
    if o.get("expected"):
        L += [f"**Size:** {o['expected']}", ""]
    if o.get("overlap"):
        L += [f"**Same files:** {o['overlap']}", ""]
    if o.get("too_big"):
        L += [f"**Too big?** {o['too_big']}", ""]
    missing = o.get("missing") or []
    L.append("**What you need to do now:** " + ("; ".join(f"{m['name']}: {m['fix']}" for m in missing) if missing
                                                 else "nothing, it starts it itself or it is all there."))
    size = f"{len(ch)} change{'s' if len(ch) != 1 else ''}" + (f", {tasks} tasks" if tasks else "")
    if risks:
        size += ". " + " ".join(f"{c['title']}: {c['risk']} risk" + (f" ({c['risk_note']})" if c.get("risk_note") else "") for c in risks)
    else:
        size += ", low risk"
    L.append(f"**How big:** {size}.")
    if o.get("packages"):
        L.append("**New packages:** " + ", ".join(str(p.get("name", p)) if isinstance(p, dict) else str(p) for p in o["packages"]))
    if o.get("later"):
        L.append("**Left for later:** " + ", ".join(o["later"]))
    if o.get("covers"):
        L.append("**Takes off the list, once merged:** " + ", ".join(o["covers"]))
    L.append("**To read it in full:** " + ", ".join(f"`{c['folder']}`" for c in ch) + " (proposal.md, specs, design.md, tasks.md)")
    if o.get("openspec"):
        L.append("**Written with OpenSpec** (`/openspec-propose`); semiPilot checked it and builds it.")
    blocked = any(c.get("objection") for c in ch)
    smaller = ["Make it smaller"] if o.get("too_big") and not o.get("openspec") else []
    return L, ([] if blocked else ["Build it"]) + smaller + ["Change something"]


def review(o: dict) -> tuple[list[str], list[str]]:
    money = _money(o.get("cost_usd_list_price"), o.get("minutes"))
    L = [f"## Built: {o.get('title')}", "", "All checks pass." + (f" It took {money}." if money else "")]
    for x in o.get("looks") or []:
        L += ["", f"**Only the look:** {x['what']}"]
    if o.get("size"):
        L += ["", f"**To review:** {o['size']}" + (f" {o['size_over']}" if o.get("size_over") else "")]
    if o.get("not_built"):
        L += ["", "**Not built:**"] + _bullets(
            f"{x['title']}: {x.get('why') or ''}" + (f" What was built is kept on the branch `{x['branch']}`." if x.get("branch") else "") for x in o["not_built"])
    first = []
    for c in o.get("built") or []:
        if c.get("risk") == "high":
            first.append(f"{c['title']} is high risk: read every commit of it.")
        for r in (c.get("read_first") or [])[:3]:
            first.append(f"Read `{r['file']}`: {r.get('why') or ''}" if isinstance(r, dict) else f"Read `{r}`")
        for a in c.get("assumptions") or []:
            first.append(f"It assumed: {a['what']}: {a['chosen']}. Agree?")
        if c.get("note"):
            first.append(f"{c['title']}: {c['note']}")
    pictures = o.get("screens") or {}
    if pictures.get("page"):
        L += ["", f"**Look at the screens before you merge:** open `{pictures['page']}` in a browser"
              + (", every screen is next to how it should look." if any(x.get("reference") for x in pictures["shots"]) else ".")]
    if pictures.get("problem"):
        L += ["", f"**No {'complete ' if pictures.get('shots') else ''}pictures of the screens:** {pictures['problem']}. Look at the app yourself before you merge."]
    found = o.get("findings") or []
    if found:
        from .stage import finding_line
        more = o.get("findings_left_out") or 0
        L += ["", f"**The reviewer found {len(found)}{' (and ' + str(more) + ' more that are not listed)' if more else ''}.** Nothing is fixed unless you say so:"]
        L += [f"{x['n']}. {finding_line(x)}" for x in found]
    if o.get("sent_back"):
        L += ["", f"{o['sent_back']} earlier finding{'s were' if o['sent_back'] != 1 else ' was'} sent back to be fixed: part of this request."]
    if first:
        L += ["", "**Look at these first:**"] + _bullets(first[:8])
        L += [f"- and {len(first) - 8} more, in the request"] if len(first) > 8 else []
    if o.get("packages"):
        L += ["", "**New packages:** " + ", ".join(map(str, o["packages"]))]
    if o.get("request"):
        L += ["", f"**Your request to review and merge:** {o['request']}"]
    elif o.get("branch"):
        L += ["", f"**Branch to review and merge:** `{o['branch']}` into `{o.get('base')}`"]
    L += ["", "Something wrong? Say what to change: it is added to the same request. Merged? Say so."]
    if o.get("later"):
        L += [f"After this, {len(o['later'])} more on the list: say \"show the list\" to see them."]
    if not found:
        return L, ["It's merged", "Change something"]
    serious = any(x.get("severity") in ("blocker", "major") for x in found)
    return L, ["Fix these first", "It's merged", "Change something"] if serious else ["It's merged", "Fix these first", "Change something"]


def look(o: dict) -> tuple[list[str], list[str]]:
    L = ["## The new look", "", str(o.get("what") or ""), "", f"{o.get('lines')} changed lines. All checks pass."]
    if o.get("note"):
        L += ["", f"**First:** {o['note']}"]
    pictures = o.get("screens") or {}
    L += ["", "**Look at it now, on your phone or in a narrow window too.** No test can tell whether it looks right. It is in your project folder "
              "already, so your running app shows it."]
    if pictures.get("page"):
        L.append(f"Pictures of the screens: open `{pictures['page']}` in a browser.")
    elif pictures.get("problem"):
        L.append(f"No pictures: {pictures['problem']}.")
    if o.get("test_diff"):
        names = ", ".join(f"`{f}`" for f in list(o.get("tests") or []) + list(o.get("specs") or []))
        L += ["", f"**These said the old look and were changed. Is that what you want?** {names}", "```diff", *o["test_diff"], "```"]
        L += [f"and {o['more_tests']} more lines: `git diff`"] if o.get("more_tests") else []
    L += ["", "The code:", "```diff", *(o.get("diff") or []), "```"] + ([f"and {o['more']} more lines: `git diff`"] if o.get("more") else [])
    return L, ["Keep it", "Change something", "Undo it"]


SIMPLE = {
    "short": lambda o: ([f"## {o.get('title')}", "", "**This changes only how it looks.** " + str(o.get("why") or ""), "",
                         "I propose the short way: no specs, one agent changes it, your checks run, and you look at it in your app before it is kept. "
                         "If it turns out to be more than the look, it goes the normal way and you approve it first."],
                        ["Do it the short way", "Write specs first", "Change something"]),
    "look": look,
    "ready": lambda o: ([f"**Not yet: {o.get('name')}.** {o.get('fix')}"], ["Done, go on", "Stop for today"]),
    "blocked": lambda o: ([f"**{o.get('title')} needs one answer:** {o.get('question')}", "Or say skip to leave that part out."], []),
    "retry": lambda o: ([f"**{o.get('title')} got stuck:** {o.get('why')}", f"What was tried: `{o.get('report')}`"],
                        ["Go on from there", "Plan it again", "Change something"]),
    "checks": lambda o: (["**Your own checks fail before anything was built:**", "```", *(o.get("output") or []), "```"],
                         ["Fix that first", "Build anyway"]),
    "next": lambda o: (["**What this request left for later:**"] + _bullets(list(o.get("left") or []) + [x["title"] if isinstance(x, dict) else x for x in o.get("later") or []])
                       + ([f"And {o['more']} more from earlier requests (\"show the list\")."] if o.get("more") else [])
                       + ["Starting it reads the project and costs usage."], ["Start that", "Not now"]),
    "keep": lambda o: (["**The edit is done:**", "```diff", *(o.get("diff") or []), "```"], ["Keep it", "Undo it"]),
    "confirm": lambda o: ([str(o.get("prompt") or "").replace("[Y/n]", "").replace("[y/N]", "").strip()], ["Yes", "No"]),
    "drop": lambda o: ([str(o.get("prompt") or "").replace("[y/N]", "").strip()], ["Yes, throw it away", "No"]),
}

# What the chat sends back for each button (`answer`, except approve and drop, which only the person's command does).
REPLIES = {"Build it": "approve", "Do it the short way": "y", "Write specs first": "n",
           "Make it smaller": "Make it smaller: only the first useful part, and the rest goes to later.",
           "Done, go on": "y", "Stop for today": "n", "Go on from there": "y", "Plan it again": "new",
           "Fix that first": "n", "Build anyway": "y", "Start that": "y", "Not now": "n", "Keep it": "y", "Undo it": "n",
           "Yes": "y", "No": "n", "Yes, throw it away": "drop", "It's merged": "go"}


def beside(o: dict, others: list[dict]) -> dict:
    """What goes on in the project's other copies, below everything else."""
    if not others:
        return o
    text = "\n".join(["**Beside this:**", *_bullets(f"{x['title']} (copy {x['copy']}): {x['state']}" for x in others)])
    o = {**o, "others": others, "show": (o["show"] + "\n\n" + text) if o.get("show") else text}
    o.setdefault("tell_the_person", "Show `show` to the person now, as it is.")
    return o


def warn(o: dict, sentence: str) -> dict:
    """Put one more sentence below what is shown."""
    if not sentence:
        return o
    o = {"tell_the_person": "Show `show` to the person now, as it is.", **o}
    return {**o, "show": (o["show"] + "\n\n" if o.get("show") else "") + f"**Update needed:** {sentence}"}


def add(o: dict) -> dict:
    st, kind = o.get("state"), o.get("kind")
    L, choices = [], []
    if st == "asking":
        if kind == "question":
            L, choices = question(o)
        elif kind in ("approve", "objection"):
            L, choices = proposal(o)
        elif kind in SIMPLE:
            L, choices = SIMPLE[kind](o)
    elif st == "review":
        L, choices = review(o)
    elif st in ("paused", "stopped", "proposed"):
        L = [f"**It stopped:** {o['why']}" if o.get("why") else f"**{o.get('title', 'It')} waits.**"]
        L += _bullets(f"{x['title']} got stuck: {x['why']}" for x in o.get("stuck") or [])
        choices = ["Go on"]
    elif st == "working":
        done = [t for c in o.get("changes") or [] for t in c.get("tasks") or []]
        L = [f"Working: {o.get('doing') or 'thinking'}" + (f", {sum(t['status'] == 'done' for t in done)} of {len(done)} tasks done" if done else "") + "."]
        L += ["", *(f"{x}  " for x in o["ahead"])] if o.get("ahead") else []
    elif st == "later":
        items = o.get("items") or []
        if not items:
            L = ["Nothing is on the list. Say what you want next."]
        else:
            L = [f"**On the list: {len(items)}**, newest request first. semiPilot offers them after a merge; nothing starts by itself.", ""]
            L += [f"{i}. **{x['title']}**" + (f": {x['summary']}" if x.get("summary") else "")
                  + (f" *(left over: {x['left_over']})*" if x.get("left_over") else "") + f" — from \"{x['from']}\""
                  for i, x in enumerate(items, 1)]
            L += ["", "To build one: say it. To take one off: \"drop <title>\"."]
        choices = []
    elif st == "idle":
        L = ["Nothing is open."] + ([f"On the list ({len(o['next'])}):"] + _bullets(o["next"]) if o.get("next") else [])
    if not L:
        return o
    out = {"tell_the_person": ("Show `show` to the person now, as it is: do not shorten or summarise it. You may add your own "
                               "opinion after it, in one or two sentences. Then ask with `choices` (an AskUserQuestion), "
                               "they may also type something else.") if choices else "Show `show` to the person now, as it is.",
           "show": "\n".join(L).strip(), "choices": choices, **({"replies": {c: REPLIES[c] for c in choices if c in REPLIES}} if choices else {})}
    return {**out, **o}
