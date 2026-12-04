# Deprecated: v7 requirements.md features

semiPilot 0.5 still builds `.semipilot/features/<slug>/requirements.md` features (removed in 0.6). For one of those:

- Review the file against the same eight checks, reading *Acceptance Criteria* for scenarios (each criterion ends
  with one `[check: <ref>]`), *Problem* / *In Scope* for coverage, *Impact Analysis* for impact and
  `risk:` in the frontmatter for the tier.
- On APPROVED and the user's explicit `approve`: set `status:` to `approved` in that file's frontmatter (only that
  line), and tell them `semipilot preflight <slug>`, then `semipilot run <slug>`.
- Suggest `semipilot migrate <slug>` to turn it into an OpenSpec change for the next round of edits.
