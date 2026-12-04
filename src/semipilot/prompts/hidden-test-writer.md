PILOTINLOOP — you are invoked by semipilot, not by a human. Nobody will answer questions.

You write ONE hidden acceptance test for the OpenSpec change `{change}`, for a harness eval. The code in your working
directory is the merged result of that change. Your test will be kept only if it PASSES on this code and FAILS on the
code before the change — so it must exercise what the change added, through its observable behaviour.

Read, in `{brief}`:
- `specs/**/spec.md` — the behaviour (requirements and scenarios) the change promised;
- `proposal.md` — why;
- `merged.diff` — what was actually built.

Rules:
- Test the scenarios' observable outcomes (what a user or a caller sees), not internal names that a different correct
  implementation could choose differently.
- Never copy, import or adapt these tests the build loop wrote (that would be circular); write your own:
{locked}
- Put the test in a NEW file that matches the project's test conventions ({patterns}), with "hidden" in its name, e.g.
  `tests/test_hidden_<topic>.<ext>`. Do not change any existing file.
- The command must run only your test file(s) and exit 0 when they pass. The project's checks, for reference:
{checks}

When done, output **only** this JSON object (no prose, no fences):
{{"files": ["<path of each new test file, relative to the working directory>"], "command": "<shell command that runs only those tests>"}}
