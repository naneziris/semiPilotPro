# Example — REJECTED

```
### SPEC-CRITIC: REJECTED
Required fix: specs/orders/spec.md — scenario "Large exports work" has no [check: ...] tag and no observable outcome; state what happens above 10 000 rows (e.g. the first 10 000 rows and the message "Export truncated to 10 000 rows") and tag it [check: export_csv_truncates_at_10000].
Also: proposal.md ## Risk is `low` but Impact lists the public /api/orders/export endpoint as a new contract — make it `medium`.
Also: design.md Open Question "stream or buffer?" changes the tasks — decide it now.
Reasoning: An untagged scenario cannot be proved by the loop and is refused before any spend; the endpoint is consumed by the reporting service (docs/cards/orders.md, public_contracts), which a green test run does not prove compatible.
→ Revise the change with OpenSpec, then run /semipilot-spec-critic export-orders-csv again.
```
