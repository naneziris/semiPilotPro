# The rules that must hold: `protect`

Skills and role prompts are advice: an agent can misread them. A few rules must hold however an agent reads its
instructions. In semiPilot those rules live in one place, `protect:` in `.semipilot/config.yaml`, and three
mechanisms enforce them:

| Mechanism | Where it acts | What it catches |
|---|---|---|
| **Deny rules** on every loop call | Inside the agent CLI, before a tool runs | Claude Code: reading or editing a protected file, running a protected command. Copilot CLI: running a protected command (it has no per-path read rule). |
| **The change scan** after every loop call | In the orchestrator, before anything is committed | A changed protected file, or an added line matching a `diff_patterns` regex (a credential). On both harnesses, in `semipilot run` / `resume` and in `semipilot chore`. |
| **Claude Code hooks** (`semipilot hooks`) | In *your own* Claude Code sessions | The same paths and commands (also behind `npx`, `pnpm dlx`, `sudo`, `&&`, …), `git push` to a protected branch, and your formatter / linter after every edit. |

The loop never loads the hooks: its Claude Code calls pass `--setting-sources ""`, so that no settings file in a
repository can widen an agent's permissions. Inside the loop, the deny rules and the change scan hold. The hooks
cover the work you do in Claude Code yourself.

## The defaults

```yaml
protect:
  paths: [".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*", "secrets/", ".secrets/"]
  commands:                 # each with a `why` that the block message repeats
    - gh / glab                                     # can merge, push, change settings
    - vercel / netlify deploy / fly deploy / flyctl deploy / firebase deploy
    - supabase db push / db reset --linked / migration up --linked / link / functions deploy / secrets
  diff_patterns:            # private keys; AWS, GitHub, GitLab, Anthropic, OpenAI, Slack, Stripe live, Google keys
    - {name: "a private key", regex: "-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"}
    - ...
```

`semipilot config` prints the full lists. Setting a list in your config **replaces** the default list, so copy
what you want to keep.

**Paths** are gitignore-like: a pattern without `/` matches a file or folder of that name at any depth (`.env`
matches `apps/web/.env`); a pattern with `/` is relative to the project (`config/prod.yml`); a trailing `/` means a
folder and everything in it. `.env.*` also covers `.env.example` — take it out of the list if your example file
holds no secrets and agents should keep it current.

**Commands** are words, then optional flags. The words must open the command; the flags may appear anywhere in it
(`supabase migration up --linked` matches `supabase migration up --db-url x --linked`, not a local
`supabase migration up`). The agent CLIs' deny-lists match on the words only, so inside the loop a rule with flags
also denies the command without them (`supabase db reset` locally). The loop's checks run outside the agents, so
this rarely matters; if an agent needs the local form, say so in the requirements and run it from a check.

**Diff patterns** are Python regexes matched against every added line. Each may carry `paths` (only there) and
`exclude` (not there), as globs:

```yaml
protect:
  diff_patterns:
    - {name: "the Supabase service-role key", regex: "SUPABASE_SERVICE_ROLE|service_role",
       why: "application code runs with the user's session so row-level security applies",
       paths: ["app/", "src/", "lib/", "components/"], exclude: ["*.test.ts"]}
    - {name: "a private key", regex: "-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"}
```

## What a block looks like

Every block says what was blocked, why, and the way forward. The matched value itself never appears, only where it
is and its first four characters.

In a change run by hand:

```
Stopped: an agent changed a protected file or added what looks like a credential; nothing was committed  [protected_change]
  the implementer (T2): src/lib/db.ts:14 adds what looks like an AWS access key (AKIA…): credentials never go into
  the repository. Way forward: take the value out of the change and read it from the environment or a secret
  store. If the match is a false positive, narrow that pattern in `protect.diff_patterns` (`paths` / `exclude`) in
  .semipilot/config.yaml. Nothing was committed; the attempt was discarded. Then `semipilot`.
```

It stops instead of retrying: an agent reaching for credentials is something a person should see. In a stage, the change is
undone and listed in the request with this reason, and the rest is built. The report lists the finding in its checkpoint
(`protect`) and never the value.

In a chore, the chore fails (`protected change: …` in `semipilot chore --history`) and its branch is dropped.

In your Claude Code session, the hook refuses the tool call and Claude sees the same why and way forward.

Tool calls that the agent CLI's own deny rules refused inside the loop are counted per role in the report's
warnings (Claude Code reports them; Copilot CLI does not). The call log names the tool; what was attempted stays
in the per-call log under `.semipilot/runs/`.

## Approving is yours

In the chat an agent passes your answers on, so one thing must not depend on its judgement: the approval. `semipilot hooks` adds an
`ask` rule for `semipilot chat approve` and `semipilot chat drop` to `.claude/settings.json`. Claude Code then asks you before it runs them,
in every permission mode, auto mode included. `semipilot chat answer` refuses a yes to a proposal, the approval has to name the stage, it
refuses to run in Claude Code while the rule is missing, and the guard hook blocks the detours it knows (another path to
`semipilot`, the answer file). The agents of a build cannot run `semipilot` at all. Like everything here it is a lock against an eager
agent, not against a hostile one. In other tools than Claude Code the rule does not exist: use that tool's own confirmation of commands.

The other `semipilot chat` commands are allowed without a prompt. They cannot approve, but they can spend usage on a proposal.

## Claude Code hooks

```bash
semipilot hooks            # install or refresh (after changing `protect` or `hooks` in the config)
semipilot hooks --check    # exit 1 unless installed and current (doctor shows the same)
semipilot hooks --remove   # take semipilot's entries out again; yours stay
```

`semipilot init --harness claude` installs them (`--no-hooks` skips it). They are:

- `.claude/hooks/semipilot_guard.py`: the guard, standard library only, so it runs without semipilot installed (it
  is a copy of `src/semipilot/guard.py`).
- `.claude/hooks/semipilot-guard.json`: the rules, generated from your config.
- Entries in `.claude/settings.json` (in private mode `settings.local.json`), merged with what is there:
  a `PreToolUse` hook on `Read|Edit|Write|MultiEdit|NotebookEdit|Grep|Bash`, a `PostToolUse` hook on edits when
  `hooks.after_edit` is set, and the `permissions.deny` rules for the protected paths and commands. Your own
  hooks and rules are kept, and `--remove` takes out exactly what semipilot added.

The hook runs `python3`. The script and its rules can be committed, so the whole team gets the same rules.

### Formatter and linter after each edit

```yaml
hooks:
  after_edit: ["npx prettier --write {file}", "npx eslint {file}"]
```

`{file}` is the edited file, relative to the project. A failing command is reported back to Claude so it fixes what
it just wrote. Keep these fast (each has 60 s): the full checks run in the loop and in CI, not after every
keystroke.

## Limits, plainly

- **These are speed bumps for an agent, not a vault.** A determined process with a shell can always find another
  way to read a file or reach a service. The real protection is that the machine running the loop holds **no
  production credentials**: no logged-in deploy CLI, no production database URL, no service keys in its
  environment. Run the loop where a mistake can only cost a branch.
- **Copilot CLI cannot deny reads by path.** On Copilot, `protect.paths` catches changes (the change scan), not
  reads. Keep secrets out of the working tree the loop runs in.
- **The change scan sees lines, not meaning.** A key split over two lines or encoded will pass. The patterns catch
  the common accident: a real key pasted into code or a test.
- **The hooks are only as current as their rules file.** `doctor` and `semipilot hooks --check` say when the config
  has changed since the last `semipilot hooks`.
