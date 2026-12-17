# semipilot

Use semiPilot without leaving the chat:

```
/semipilot what I want      start something, or correct the request that is open
/semipilot                  where are we, and what is next
```

It asks semiPilot's questions here, shows what would be built in plain words, takes your approval (Claude Code asks you once more:
that prompt is the lock), and tells you when the build is done or needs you. The build runs in a process of its own, so you can
close the chat. Afterwards the skill leads you through the review. It never approves, pushes or merges for you.

It needs the `semipilot` command and, in Claude Code, the rules that `semipilot init` (or `semipilot hooks`) installs.

| File | Purpose |
|---|---|
| `SKILL.md` | How the chat drives semiPilot, and what it never does |
| `references/reading-the-report.md` | A change's report, section by section, in order of risk |
| `references/stop-reasons.md` | Every reason a change stopped, and the next step |
