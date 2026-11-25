# Metrics: `semipilot metrics`

One line per feature, built from facts the loop already records. There is nothing to fill in and nothing to append.

```bash
semipilot metrics            # a summary line and the table
semipilot metrics --write    # the same into .semipilot/metrics.md
semipilot metrics --json     # the rows, for your own charts
```

The numbers come from each feature's checkpoint (`implementation-progress.json`). It is committed on the run branch
and reaches the base branch with the merge, so run `metrics` on the base branch to see every merged feature. The
file is regenerated, never appended to, so two branches never conflict over it. In private mode the checkpoints
stay local, and so do the metrics.

| Column | Meaning |
|---|---|
| first pass | The run completed; the critics accepted the first plan; nobody sent the plan back; every task passed on its first attempt; the final checks passed; the reviewer agent did not ask for changes. |
| rework | Implementer attempts beyond the first, summed over the tasks, plus plans a person sent back (`semipilot replan`). |
| drift | Diff against the plan. `major`: an attempt was reverted for leaving its files. `minor`: files outside the plan, within the tolerance. `none` otherwise. |
| plan → MR | Hours from the plan's approval (by a person at medium/high risk, else by the critics) to `semipilot mr`. |
| rejected by | Critic rounds that rejected the plan · plans a person sent back · tasks left blocked. |
| review | The reviewer agent's verdict. |
| cost | Dollars (Claude Code), or premium requests (Copilot CLI). |

What the loop cannot see: whether the merge request was merged as it was, or changed in review. Track that with
your forge's own numbers.
