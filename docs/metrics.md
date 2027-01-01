# Metrics: `semipilot metrics`

One line per change, built from facts the loop already records. There is nothing to fill in and nothing to append.

```bash
semipilot metrics            # a summary line and the table
semipilot metrics --write    # the same into .semipilot/metrics.md
semipilot metrics --json     # the rows, for your own charts
```

The numbers come from each change's `record.json` (while it is built: its checkpoint, `implementation-progress.json`). It
reaches the base branch with the merge, so run `metrics` on the base branch to see every merged change. The
file is regenerated, never appended to, so two branches never conflict over it. In private mode the checkpoints
stay local, and so do the metrics.

| Column | Meaning |
|---|---|
| first pass | The run completed; the critics accepted the first plan; nobody sent the plan back; every task passed on its first attempt; the final checks passed without a repair; the reviewer agent did not ask for changes. |
| rework | Implementer attempts beyond the first, summed over the tasks, plus plans a person sent back (`semipilot replan`). |
| drift | Diff against the plan. `major`: an attempt was reverted for leaving its files. `minor`: files outside the plan, within the tolerance. `none` otherwise. |
| plan → MR | Hours from the plan's approval to `semipilot mr`; `—` for a change built in a stage. |
| rejected by | Critic rounds that rejected the plan · plans a person sent back · tasks left blocked. |
| review | The reviewer agent's verdict. |
| cost | Dollars (Claude Code), or premium requests (Copilot CLI). |

**Light builds**, and changes built in a chat and proven by `semipilot verify`, get a row from their
`verification.json`, with status `interactive` — or `interactive (late)` when the mode was declared after the build
(`semipilot verify --interactive`) — and `—` in the loop's columns. The summary line adds how many there are, their
share of delivered changes, how many were declared late and how many were medium risk.

**Everything on this computer.** Below the summary: all agent calls in `.semipilot/runs/`, by kind, with their share of the cost. That includes
what the table leaves out: writing and reviewing specs, light builds, what was undone. It is only what ran on this computer, so a colleague
sees other numbers. The last line says how many past builds ended inside the range of times semiPilot would have shown for them.

What the loop cannot see: whether the merge request was merged as it was, or changed in review. Track that with
your forge's own numbers.
