# The `semipilot` OpenSpec schema

Installed into `openspec/schemas/semipilot/` by `semipilot init`. A fork of OpenSpec's built-in `spec-driven` schema
(OpenSpec 2.2, MIT licence, see LICENSE-OpenSpec) with five additions:

1. Every scenario heading carries a check tag: `#### Scenario: <name> [check: <test name>]`.
2. `proposal.md` has a `## Risk` section (`low | medium | high` + one sentence), optional `Tags:` and `Type:` lines,
   and an Impact section written from the knowledge layer when there is one.
3. Sizing: at most ~8 tasks of ~5 files each, otherwise a first slice.
4. An `approval` artifact (`semipilot/approval.json`) that `apply` requires, written only by
   `semipilot spec approve` after the spec critic's APPROVED and the human's `approve`.
5. A `Delivery: loop | interactive` line in the proposal (default `loop`). The apply instruction branches on it:
   `loop` sends the user to `semipilot run`; `interactive` builds in the chat and ends with `semipilot verify`.
   Interactive is allowed for low risk, for medium only with a reason, never for high.

Refresh it with `semipilot init --force`. Do not edit it in place: fork it under another name instead.
