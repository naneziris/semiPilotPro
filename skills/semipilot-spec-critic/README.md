# semipilot-spec-critic

Gate 1 of semiPilot for OpenSpec: a rigorous, separate review of an OpenSpec change (`openspec/changes/<id>/`)
before anyone builds it. Eight checks — observable scenarios with a `[check: <test>]` tag, coverage, consistency with
the knowledge layer and architecture, a real Impact section, edge cases, no blocking design questions, size, risk
tier — and one verdict: `APPROVED` or `REJECTED` with the single most important fix first. On the user's explicit
`approve` it runs `semipilot spec approve <id>`, which writes `semipilot/approval.json` pinned to a content hash of
the change. `semipilot run` refuses a change without it, or one edited since.

Part of the [semiPilot](https://github.com/naneziris/semiPilotPro) suite; works on any change that uses the
`semipilot` OpenSpec schema (`semipilot init` installs it).

semiPilot runs this review by itself, in a fresh read-only process, for every change before it asks for your approval.

## Use it by hand

```
/semipilot-spec-critic export-orders-csv
…  ### SPEC-CRITIC: APPROVED …
approve
```

No id → it reviews the most recently modified unapproved semipilot change and says which one.

## Files

- `references/gate1-checklist.md` — the eight checks, with what to reject on.
- `examples/` — an approved and a rejected verdict.
