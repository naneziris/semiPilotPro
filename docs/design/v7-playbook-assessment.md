# v7 (0.4) — design record: the AI-native SDLC playbook, assessed

2026-11-25. Why 0.4 looks the way it does. The starting point was a change handout written against Anthropic's
[AI-native SDLC playbook](https://claude.com/resources/articles/the-ai-native-sdlc-playbook): each stage commits a
version-controlled artifact that starts the next one, people make the judgment calls at gates, machines do the
verification. The handout was written against the v3 manual pipeline (five Copilot agents, a YAML rail, `.wiki/`),
not against 0.3. This record keeps what that comparison found, in our own words, and what was decided.

## Where 0.3 already agreed

| Handout | 0.3 |
|---|---|
| Move to Claude Code | The loop has run on Claude Code or Copilot CLI since 0.2; the interactive steps are skills for either. |
| Replace the YAML rail with artifacts | Gone since 0.1. Per feature: `requirements.md` → `implementation-plan.md` → commits → `report.md`, all committed; the orchestrator is a state machine in Python. |
| Gate A (intent + spec) | Gate 1: `/semipilot-spec-critic`, then the person approves (`status: approved`). |
| Gate B (plan) | `plan_approval` for medium and high risk; the plan's paths can raise the tier. |
| Gate C (PR), no agent pushes | Agents are denied `git push`; only `semipilot mr` pushes, and opens a draft. |
| Testable acceptance criteria | Preflight refuses a criterion without `[check: <ref>]`. |
| Failing test first; no test edits during a fix | The test-writer runs before any implementer; tests are locked by checksum and must fail first (red check). |
| A reviewer in a fresh context | One read-only process after the last task, with a rubric; advice, never a gate. |
| Done = the checks pass | The orchestrator runs them after every task and again as a full suite. |
| Rejection log | `rejection-log.md` per feature. |
| Intake from the forge | `semipilot intake` (GitHub and GitLab). |

## What 0.4 adds, and why

| Gap | Why it matters | 0.4 |
|---|---|---|
| **Rules that must hold were partly advice.** No secret file, deploy command or credential was named anywhere. | Advice is read, and can be misread. A rule that must hold needs a mechanism. | `protect:` — one rule set; deny rules on every call; a change scan after every call that stops the run before a commit (`protected_change`); every block says why and the way forward. |
| **Project hooks do not reach the loop.** The loop passes `--setting-sources ""` on purpose. | Hooks in `.claude/settings.json` would have passed a test against interactive Claude Code and left the loop unprotected. | Rules that must hold live in the orchestrator and in the deny-lists (both harnesses). Hooks are for the person's own Claude Code sessions: `semipilot hooks`, a stdlib-only copy of the same guard. |
| **"Done" had no evidence attached.** The request said "checks: pass". | The reviewer should not have to rerun the checks to believe them. | Every check's command and output tail is kept (redacted) and pasted into the request; no output means "not verified", said plainly. |
| **No way to measure the setup itself.** | A change to instructions, skills or the knowledge layer was judged by feel. The open question of whether the knowledge layer helps could not be settled. | `semipilot eval`: past tasks, hidden acceptance tests, N runs per variant, a noise margin on every comparison, gates against a baseline. |
| **No per-feature numbers.** | Without first-pass rate, rework or drift, nobody can say whether the loop is improving. | `semipilot metrics`, computed from the checkpoints; generated, never appended, so no merge conflicts. |

## Decisions and their reasons

- **Keep the artifact names.** `requirements.md` already holds intent and spec; splitting it into `intent.md` and
  `spec.md` buys a rename for every existing user and nothing for the loop. Decided in September and unchanged.
- **Do not commit `plan.md` as the implementer's input, and keep the checkpoint.** `plan.json` lives outside the
  repository so the implementer cannot read the plan; the checkpoint holds what git does not (budgets, spend, the
  hash of the approved plan, retries). "Git state is the pipeline state" would lose information, not simplify.
- **No verifier agent.** The orchestrator runs the checks; that is deterministic and cannot be talked into a pass.
  An agent reporting that it ran them is weaker evidence. What the handout wanted from a verifier (evidence) is
  the check output in the request.
- **Refine and spec-critic stay separate skills.** Merging them lets the author grade its own spec.
- **Plan approval stays tied to the risk tier.** A gate on every plan teaches people to approve by reflex; the
  0.3 reasoning holds.
- **Deny-lists match words, the hooks also match flags.** Neither CLI's rule syntax reliably matches a flag
  anywhere in a command, so a rule like `supabase db reset --linked` is denied as `supabase db reset` in the loop.
  Over-denying inside the loop is the safe side: the checks run outside the agents.
- **Stop, don't retry, on a protected change.** An agent reaching for credentials is a signal for a person, not a
  test failure to iterate on. The attempt is discarded and does not count.
- **Never show the matched value.** Messages, the report and the checkpoint name the file, the line and the rule,
  with the first four characters at most. Check output is redacted with the same patterns before it is stored.
- **Evals are on demand, not on every change.** Each trial is a full loop run. Ten tasks × three runs × two
  variants is sixty runs; with that few trials, a ten-point difference is usually noise, and the report says so
  instead of letting a lucky run gate a merge.
- **`protect` is described as a speed bump.** The honest protection is a loop machine without production
  credentials; the docs say that first.

## Deliberately not built

- **UI screenshot loops.** The loop's agents have no network and no browser; a visual check belongs in the
  project's checks (a Playwright run), where the orchestrator already runs it.
- **The autonomous overnight loop with parallel worktrees.** The loop is already the unattended part. Running two at
  a time only lengthens the queue in front of one reviewer (unchanged from 0.3).
- **Per-feature product specifics** (Supabase RLS rules, a service-key pattern) in the defaults. They are examples in
  [protect.md](../protect.md); a project names its own.

## Not verified at the time of writing

- The Claude Code hook protocol (stdin JSON, exit 2 blocks) and permission-rule path syntax against a live Claude
  Code: tested with a script that runs the hook as a separate process, not inside Claude Code.
- Copilot CLI's `shell(<words>)` matching for multi-word rules beyond the `git push` form the defaults already use.
- `semipilot eval` against a live agent CLI: tested against the fake agent only.
