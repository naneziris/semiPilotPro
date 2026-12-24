# Gate 1 checklist (OpenSpec change)

Work through all of them. A change fails Gate 1 if any item fails; report all failures in one verdict so the author
fixes them in one round.

## 1. Observable, tagged scenarios
- Every `#### Scenario:` under ADDED or MODIFIED requirements describes an outcome someone could observe (UI text,
  return value, file content, HTTP status, persisted row) with a WHEN (or GIVEN) and a THEN — not a quality
  ("robust", "clean", "fast").
- Every scenario heading ends with exactly one `[check: <ref>]`; refs are unique across the change.
- Each ref is a test name in the repository's naming style (or `lint` / `typecheck` / `build`), and a test with that
  name could actually assert the scenario as written.
- Scenarios carry no implementation hints (file, class, function, library names).
- **Reject when:** a scenario is untagged, tagged with something no check could prove, bundles two behaviours, or
  two scenarios share a ref. (`semipilot spec approve` and preflight refuse untagged and duplicate refs anyway — catch
  them here so the author fixes everything at once.)

## 2. Coverage
- Every bullet of *What Changes* is covered by at least one requirement with a scenario.
- No requirement goes beyond *Why* / *What Changes* (silent scope creep).
- MODIFIED requirements contain the whole updated block (OpenSpec replaces it on archive); REMOVED ones have a Reason
  and a Migration.
- **Reject when:** a change item has no scenario, a scenario adds unrequested behaviour, or a MODIFIED block is partial.

## 3. Consistency with the knowledge layer and architecture
- No scenario needs data the current schema/types cannot represent.
- No scenario contradicts a card's invariants or public contracts, an ADR (`docs/decisions.md`) or a dependency rule
  (`docs/dependencies.md`).
- Behaviour lives in the specs, structure in the cards: a fact stated in both, differently, is a finding.
- **Reject with a citation:** the card line, ADR number, type or file.

## 4. The Impact section is real
- Modules named actually own the behaviour (verify in the cards' `code:` paths or the code).
- With a knowledge layer: the tags (spec domains, or the `Tags:` line) resolve, at least one tag has a card, and the
  Impact lists the contracts at risk and the invariants that constrain the change.
- **Reject when:** the analysis names the wrong owner, misses an obvious consumer, or a tag resolves to nothing.

## 5. Edge cases
- Empty / null input, authorization, concurrency, and the failure modes of each external dependency the idea
  implies are either scenarios or explicitly out of scope in the proposal.
- **Reject when:** an implied edge case is silently missing — the unattended loop will guess.

## 6. Design open questions
- Any *Open Questions* in design.md are truly deferrable: none would change the specs, the approach or the tasks.
- Decisions that touch a public interface are made, not open.

## 7. Size
- tasks.md has roughly ≤ 8 tasks, each plausibly ≤ 5 files.
- **Reject when larger**, with a proposed first slice ("Slice 1: Addition and Multiplication; move Division to a
  second change").
- With `Files:` / `Checks:` lines below the items (`Delivery: interactive` needs none), no planner comes after you. Look at the
  code and check, item by item:
  - `Files:` names every file the item must change, also the caller, the type or the configuration that has to change with it, and the
    existing ones exist.
  - Each ref stands in one item, and can pass when that item and the ones before it are built.
  - `Creates:` has the signatures the scenarios need, and no two items or design.md say something different about one.
- **Reject when** a file is missing without which the item cannot work, a ref stands in an item after which it cannot pass, or a
  signature contradicts design.md. Not for a file that is merely unnecessary.

## 8. Risk tier
- proposal.md has `## Risk` whose first word is `low`, `medium` or `high`, followed by one sentence on what the tests
  would not catch.
- It is not `low` when the change touches authentication or authorization, money, a data migration or deletion, or a
  public contract another system uses — a green test run does not prove those right.
- It is not `high` for a change whose mistakes the tests catch and a revert undoes.
- **Reject when:** the tier is missing, the sentence is missing, or the tier is too low for what the Impact says. A
  tier that seems too high is a note for the reviewer, not a rejection.

## 9. Delivery
- No `Delivery:` line, or `Delivery: loop`: nothing to check.
- `Delivery: interactive` is for small changes where the loop costs more than it protects. It is allowed at `low`; at
  `medium` only with a reason on the same line; never at `high` (`semipilot spec approve` refuses it).
- Interactive changes are proven afterwards by `semipilot verify`: every check ref has a test, the checks pass, protect
  is clean. It cannot prove the tests were written before the code, so the scenarios must be ones a test written
  afterwards still pins down (exact values, error cases), not ones such a test could be bent to fit.
- **Reject when:** interactive at `high`; interactive at `medium` without a reason or with one that does not hold up
  (more than ~3 tasks, cross-module work, a migration, a public contract); or interactive with scenarios that only a
  test written first would keep honest.

## Not reasons to reject
Wording preferences, formatting, a different but equally valid scope split, or anything the builder can decide
(private names, algorithms, one file more or less than you would touch). Put those in *Notes for the reviewer* if they matter.
