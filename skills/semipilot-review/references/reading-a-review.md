# Reading a review

- **Verdict**: `ship` (every rubric item passes, nothing above minor), `ship, with notes`, or `needs changes` (a rubric item
  failed or a finding is a blocker). Advice for the person who reviews, never an approval.
- **Limits of this review**: what the reviewer could not see. "Reviewed from the diff alone" means it did not read the code
  around the change: findings about callers, contracts or tests elsewhere may be missing.
- **Read first**: the places to open first, in order. The most useful part.
- **Findings**: `blocker` should not merge as it is; `major` will likely cost time later; `minor` worth fixing.
- **Rubric**: spec fidelity, test honesty, boundaries, simplicity, failure handling, security and data, readability,
  assumptions. `concern` means a human should look; `fail` means it should not merge as it is.

A finding can be wrong. Open the file and line before you pass it on, and say so when you disagree.
