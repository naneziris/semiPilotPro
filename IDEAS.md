# Ideas for later

What is not built yet, one line each, with what it would have saved. 0.8 came earlier than planned: the first real project showed
that the terminal conversation itself was the problem.

| Date | Idea | What it would have saved |
|---|---|---|
| 2026-12-17 | More than one risky change per stage, when their plans do not touch each other | shorter stages in projects with many migrations |
| 2026-12-17 | Build independent changes of a stage side by side (removed in 0.7: one at a time is simpler, and the review is the slow part) | hours of waiting per stage, if that ever matters |
| 2026-12-17 | Show what the agent is doing inside a call (the file it reads, the command it runs): needs the CLIs' streaming output | the last doubt about a long call |
| 2026-12-17 | Let the planner build on the drafter's `tasks.md` instead of planning from nothing. Measure with `semipilot eval` first | part of the planner's cost (15 % of the first project) |
| 2026-12-17 | Fewer bookkeeping commits on the stage branch (squash and merge hides them) | a commit list of 17 for one feature |
| 2026-12-17 | Ask for a missing package during a build instead of leaving the change stuck | one stage per forgotten package |
