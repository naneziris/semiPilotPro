# semipilot

Ask about what semiPilot did, in your agent's chat: *where are we*, *why was the import left out*, *what should I read
first in this request*, *what did it assume*.

semiPilot itself runs in a terminal, with two things to type:

```
semipilot "what I want"     start something, or correct the request that is open
semipilot                   continue: whatever is next
```

The skill reads `semipilot status`, the reports and the commits, and walks you through the review. It never starts,
approves, pushes or merges anything. You do not need it to use semiPilot.

| File | Purpose |
|---|---|
| `SKILL.md` | What it explains, and what it never does |
| `references/reading-the-report.md` | A change's report, section by section, in order of risk |
| `references/stop-reasons.md` | Every reason a change stopped, and the next step |
