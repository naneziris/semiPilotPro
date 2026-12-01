# Example — APPROVED, then approval recorded

```
### SPEC-CRITIC: APPROVED
Risk tier: low — during the run you will not be asked for anything
Notes for the reviewer: the 10 000-row cap is a product decision — confirm it with whoever owns the admin UI.
Scenarios (scenario → check):
1. orders › CSV export › Filtered export → `export_csv_respects_filters`
2. orders › CSV export › Columns match the table → `export_csv_columns_match_table`
3. orders › CSV export › Empty list → `export_csv_empty_list`
4. orders › CSV export › Truncated at 10 000 rows → `export_csv_truncates_at_10000`
5. orders › CSV export › Values are escaped → `export_csv_escapes_values`
→ Reply `approve` to approve the change, or tell me what to change.
```

The user replies `approve`. The skill runs:

```
$ semipilot spec approve export-orders-csv
approved: openspec/changes/export-orders-csv/semipilot/approval.json (content hash pinned — an edit to the change needs a new approval)
Next, in a plain terminal tab on your base branch:  semipilot run export-orders-csv
```

and answers:

> Approved. Next, in a terminal on your base branch: `semipilot preflight export-orders-csv` (the planner's
> questions), then `semipilot run export-orders-csv`. Editing the change from now on needs a new approval.
