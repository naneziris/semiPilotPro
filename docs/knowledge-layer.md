# The knowledge layer

A deterministic map of your codebase that agents read instead of searching: one **card** per module, a
**closed vocabulary** of tags, and `scripts/kb/kb.py`, which turns tags into an exact reading list and keeps the map
honest. Same tags in, same files out — for every agent, every run, every reviewer.

## Principles

1. **Determinism over semantics.** Retrieval is a walk over explicit, reviewed metadata, never semantic search.
2. **Progressive disclosure.** A tiny always-loaded router (`AGENTS.md`) → tags → cards → deep docs → code, each rung
   loaded only when the one above says so. Context cost scales with the task, not the codebase.
3. **Generated files are validated, not committed** — except one small reviewable index (`manifest.json`).
4. **Staleness is the #1 failure mode.** Stale metadata loads the wrong files with full confidence. Freshness is
   enforced by a hook and CI, not hoped for.
5. **Humans own the vocabulary.** A new tag appears in the proposal you approve; a card in the request you review.

## The pieces

| Piece | Where |
|---|---|
| Closed vocabulary — 20–50 tags, one owning card each | `docs/cards/_vocabulary.md` |
| Module cards — frontmatter + 3–8 sentence summary, ≤ 80 lines | `docs/cards/<module>.md` |
| Manifest — generated, committed | `docs/cards/manifest.json` |
| Deep docs | `docs/deep/*.md` |
| Router + invariants | `AGENTS.md` (ends with the knowledge router block) |
| Area rules | `.github/instructions/*.instructions.md` (`applyTo` globs) |
| ADRs, dependency policy, changelog | `docs/decisions.md`, `docs/dependencies.md`, `docs/CHANGELOG.md` |
| The tool | `scripts/kb/kb.py` — Python 3.9+, standard library and git only |
| Enforcement | `.githooks/pre-commit`, `.github/workflows/knowledge-layer.yml` |

A card:

```markdown
---
id: shop.orders
owns: [orders, order-search]
depends_on: [shop.db, shop.auth]
public_contracts:
  - "listOrders(filters, page) -> OrderPage  (src/orders/service.ts)"
code:
  - src/orders/
docs:
  - docs/deep/order-status-machine.md
invariants:
  - "Every order query goes through listOrders(); never query the orders table directly"
---
Orders owns the order lifecycle … (3–8 sentences)
```

Every tag and every code path has exactly one owning card (for nested paths the longest claim wins), so "whose file
is this?" never has two answers. Full schema and every validation error:
[skills/semipilot-knowledge/references/card-format.md](../skills/semipilot-knowledge/references/card-format.md).

## The tool

```bash
python3 scripts/kb/kb.py validate                 # cards well-formed, paths exist, edges resolve   (exit 1 on error)
python3 scripts/kb/kb.py index [--check]          # write the manifest; --check fails when it is stale
python3 scripts/kb/kb.py resolve --tags a,b [--json]   # tags → cards (L1), deep docs (L2), code paths (L3)
python3 scripts/kb/kb.py drift [--verbose]        # real imports vs declared depends_on      (exit 1 on drift)
python3 scripts/kb/kb.py guard [--files …]        # card-owned code changed without its card (never fails)
python3 scripts/kb/kb.py catchup [--mark]         # cards made stale since your personal baseline
```

`semipilot kb <command>` runs the same tool from anywhere in the project. `resolve` walks one hop along
`depends_on` **and** along reverse dependents, so a change to a shared module brings in its consumers.

`drift` reads the real import graph: TypeScript/JavaScript (`import … from`, `export … from`, `import()`,
`require()`, with path aliases) and Python (`import`, `from … import`, relative imports). Configure the layout in
`scripts/kb/kb.config.json`:

```json
{ "srcDirs": ["src"], "aliases": { "@/": "src/" }, "extensions": [".ts", ".tsx", ".js", ".jsx", ".mjs", ".py"] }
```

Monorepo: list the package roots in `srcDirs` and map workspace aliases (`"@acme/": "packages/"`). The JS extractor
is a deliberately simple pattern match (no compiler needed): comments and template literals are ignored, but an
import-looking sequence inside an ordinary string literal can still show up as DRIFT, and packages resolved only
through `package.json` `exports` are not followed.

## Install

`semipilot init` installs it: `kb.py`, its config, the commit hook, the CI workflow, the templates, and the knowledge router in
`AGENTS.md`. It never overwrites knowledge content. Once per clone, every teammate:

```bash
git config core.hooksPath .githooks       # the exact path `init` prints
```

To install it later, or with another prefix for the card ids: `semipilot kb init --system shop`. Not wanted:
`semipilot init --no-knowledge`, or `knowledge_layer: {mode: off}`. In a monorepo subfolder the CI workflow goes to the repository
root, one per project. If `core.hooksPath` already points at another hook manager (husky, pre-commit), call `.githooks/pre-commit`
from your existing hook.

**A new project** needs nothing else: every change writes the cards of the modules it builds.

**An existing codebase** can be mapped once: `/semipilot-knowledge bootstrap` in your agent's chat. Inventory → vocabulary (gate) →
instructions (gate) → card list (gate) → cards in batches of ~5 (gate each) → `drift` to green. Budget ½–2 days of review. Without
it, the cards grow with the changes.

## Day to day

| When | Do | Cost |
|---|---|---|
| Starting a change | `/semipilot-knowledge impact <change>` — tags → resolve → impact brief | small |
| Building with semiPilot | nothing: the task that changes a module updates its card | no extra agent call |
| After any other change | `/semipilot-knowledge sync` | small |
| A new module | `/semipilot-knowledge new-card <module>` | small |
| After pulling teammates' work | `kb catchup`, fix flagged cards, `kb catchup --mark` | zero to detect |
| Every commit | the hook: `validate`, `index --check`, `guard` | zero |
| Every PR | CI: `validate` + manifest (blocking), `drift` (warning), `guard` (summary) | zero |

Retrieval, validation, freshness and enforcement are scripts and cost nothing; tokens are spent once to build the
knowledge and a little per change to keep it true.

## In a build

- A change's tags are the OpenSpec spec domains it touches (or its proposal's `Tags:` line). Before every agent call they are
  resolved to the exact cards, docs and code paths to read.
- **A new area** of the product gets a tag in the vocabulary. It is in the proposal you approve (*New knowledge areas*).
- **The implementer updates the card** of the module it changes, in the same task and commit, and writes the card of a module it
  creates. That is part of the work it does anyway, not another call.
- **A script checks it** after every attempt: the cards are valid, and by a change's last task every tag has one. If not, the
  attempt failed and the agent gets the errors. The manifest is regenerated by the script.
- Agents never touch the vocabulary or the manifest. ADRs, the dependency policy and the instructions file stay yours.

## Coming from the Node scripts

Layers installed before v0.2 used `scripts/kb/kb-*.mjs`. They keep working: semiPilot detects them and calls
`node`. To switch, run `semipilot kb init --force` — it adds `kb.py` and rewrites only the hook and the CI workflow;
cards, vocabulary and docs are untouched, and the existing `manifest.json` is accepted as-is. Then delete the
`.mjs` files and the `kb:*` scripts in `package.json`. See [upgrading.md](upgrading.md).
