# Ideas for later

0.7.0 is locked. Until it has carried a real project to production, only a **blocking bug** changes it: one
that stops the work and has no workaround. Its fix comes with a test, and the version goes up (0.7.1). Everything else is written down
here, one line each, with what it would have saved. After the project is live, this list decides 0.8.

| Date | Idea | What it would have saved |
|---|---|---|
| 2026-12-17 | More than one risky change per stage, when their plans do not touch each other | shorter stages in projects with many migrations |
| 2026-12-17 | Build independent changes of a stage side by side (removed in 0.7: one at a time is simpler, and the review is the slow part) | hours of waiting per stage, if that ever matters |
| 2026-12-17 | Show what the agent is doing inside a call (the file it reads, the command it runs): needs the CLIs' streaming output | the last doubt about a long call |
| 2026-12-17 | Ask for a missing package during a build instead of leaving the change stuck | one stage per forgotten package |
