# Risk and review

semiPilot can build far more than a person can read. The limit on what it should do alone is therefore not what it can build but
**what can be verified cheaply**: where a machine can prove "done", it runs alone; where only a person can catch a wrong call, a
person looks.

## Risk

Every change has a risk, the first word of `## Risk` in its proposal, followed by one sentence on what the tests would not catch.
The critic rejects one that is missing or too low.

| Risk | What it adds | For |
|---|---|---|
| `low` | nothing: your checks are the gate | mistakes the tests catch and a revert undoes |
| `medium` | you approve the plan, together with the stage | decisions that outlive the change: a schema, an API shape, a new dependency between modules |
| `high` | the same, and the request says *Read every commit* | auth, money, migrations and deletion, public contracts, AI features that act on user data |

**Paths can raise the risk, never lower it.** A plan whose files match `autonomy.escalate` is at least that risky, whatever the
proposal says. Out of the box:

```yaml
autonomy:
  escalate:
    medium: ["**/auth/**", "**/billing/**", "**/payments/**", "**/migrations/**", "**/*.sql",
             ".github/workflows/**", ".gitlab-ci.yml"]
    high: []
```

Your list replaces the default. In a stage, a change that only turns out to be risky while it is planned is left out and proposed
again with its plan in the next stage ([stages.md](stages.md#risk)). If that happens for a path you trust, take the path out.

Do not make everything `high`. A person asked to read every commit of a harmless change stops reading carefully, and then the
word means nothing where it matters.

## Red before green

Locked tests are the definition of done, so a test that cannot fail is a hole in the gate. Right after the tests of a full build
are locked, before any implementation exists, each task's tests are run and **must fail**. One that already passes is flagged in
the report and the request. It usually means that the test asserts nothing about the change, or that the behaviour exists already.

It needs a check whose command uses `{task_tests}`; `tests.red_check: off` turns it off, `halt` makes it a reason to stop.

## The reviewer agent

After the last task of a full build, one read-only call reads the whole diff and grades it: spec fidelity, test honesty,
boundaries, simplicity, failure handling, security and data, readability, assumptions. It names the places a person should open
first.

- It is **advice**. It never blocks anything and cannot change anything.
- It is **not a second approval**. An agent grading an agent's work shares its blind spots. A clean rubric proves nothing.
- The rubric is yours to change: copy `src/semipilot/roles/reviewer.md` to `.semipilot/roles/reviewer.md`. `review.agent: false`
  turns the call off.

## The report

`semipilot review <id>` prints the report of every full build. It is also the source of its section in the request:

| Part | What it tells you |
|---|---|
| Risk, reviewer verdict, *Needs attention* | facts: blockers, failed final checks, tests green before the code |
| **Read first** | assumptions, the reviewer's blockers and majors, test fixes, files outside the plan, retries |
| **Evidence per scenario** | scenario → test → task → commit → red first? |
| **Where the change is**, **reading order** | files by size, with the task that planned each; `git show` per task |
| **Rubric** | the reviewer's scores with evidence |

It makes the review faster; it does not make it optional. If a branch is merged on the strength of a green rubric, nobody has read
the code, and the gap between what exists and what anybody understands grows with every stage, with the tests green.

## By hand

For a single change outside a stage ([openspec.md](openspec.md#a-change-you-wrote-yourself)) the gates are stops of the run:
`semipilot go <id>` shows the plan and asks for your yes; `semipilot replan <id> -m "<what to change>"` sends it back.
`autonomy.tiers.<tier>.task_review: true` adds a stop after every task: `go` accepts it, `semipilot rollback <id> <task>` rejects
it. Exit code 3 means "waiting for you".
