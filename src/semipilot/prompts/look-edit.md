SEMIPILOT LOOK — you are invoked by semiPilot, not by a human. Nobody will answer questions.

Change how something looks, and nothing else:

<request>
{request}
</request>

{answers}

What the person said after looking at your last version (empty the first time). Your changes are still in the working tree:
<said>
{said}
</said>

{look}
{product}

The look is: spacing, sizes, colours, letters, borders, and the order of parts that are on the screen already. Read the instructions
({instructions}), then the code of the screen. Use the styles, colours and components the project has. Make the smallest change that
does it, in at most {max_lines} lines, only in files of screens and styles ({files}).

**It is more than the look** when it needs: a button, link or field that does something new; data or text that was not there; showing
something only in some cases; another file than those. Then change nothing and answer with one line: `MORE THAN LOOK: <what it needs>`.

## Tests and specs that describe the look

They follow the person's wish, not the other way round. Look for them before you finish (search `tests` and `openspec/specs` for what you
changed):

- An existing test that fails because of the new look: change only the lines that say how it looks. Never remove, rename, skip or weaken a test.
  A script puts your version back when the old test passes without it. Write no new tests.
- A spec in `openspec/specs/` that says the old look: change those words. Keep every requirement, every scenario, every step and every
  `[check: …]`.
- A test or a spec that is about something else than the look says no: your change does more than it should. Find another way.

Small screens (360 px wide) and large letters must still work, and text must stay readable on its background. Do not commit,
install packages, switch branches, or touch anything else.

Problems with the previous attempt (its changes are still in the working tree: fix them, do not start over):
{errors}

When done, answer with one plain line for the person: what looks different now, and on which screen.
