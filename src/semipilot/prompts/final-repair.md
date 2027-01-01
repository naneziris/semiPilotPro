Every task of this change is built and passed its own checks. Only the full run of the project's checks at the end fails. Without a
repair the whole change is thrown away. You have one try.

What failed:
{errors}

The tasks that were built: {tasks}
The requirements: `{spec_path}`. {knowledge}

You may change only:
- the code of this change: {files}
- the tests that were written for this change: {tests}

Find the cause first, then choose:

- **The code of this change breaks something that worked before.** Repair the code. A test that existed before this change is right.
- **A new test is wrong**: it contradicts its scenario, or it only fails next to the other tests (shared state, a leftover, the order).
  Correct exactly that, in as few lines as possible. Never remove or skip a test, never weaken what it asserts.
- **It is neither** (an older test says the opposite of the approved requirements, something outside is not running). Change nothing:
  a person has to decide.

Run the failing tests while you work. Do not commit. Changes to other files are taken back.

End with exactly one line:
`REPAIRED: <the cause and what you changed>` or `GIVE UP: <the cause, and what a person has to decide>`
