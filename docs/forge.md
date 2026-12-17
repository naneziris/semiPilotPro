# Issues in, requests out

semiPilot reads issues and opens draft requests with your forge's own CLI: `gh` for GitHub, `glab` for GitLab. You install it and
log in yourself. semiPilot never reads, stores or passes a token.

```
semipilot "#12"   ──▶  the stage  ──▶  one draft request, "Closes #12"  ──▶  you merge it
```

The provider is detected from the `origin` remote's URL (`github` or `gitlab` in it). For a server under another name:

```yaml
forge:
  provider: gitlab        # auto | github | gitlab | none
  base: null              # the request's target; null = the branch you started from
  draft: true
```

`semipilot doctor` shows what it found. `provider: none`, or no CLI: semiPilot says which branch to merge, and you open the request.

## Issues

`semipilot "#12"`, or the issue's URL. The issue becomes the request of a stage; `Closes #12` is added when the stage covers all
of it.

**An issue is input from outside.** Anyone who can file one can write text that reads like instructions. Agents are told to treat
it as a description of a wish, and you approve what they made of it before anything is built. That approval is the real protection.

## Requests

After a finished build the program pushes the stage's branch and opens one draft request into the branch you started from. A
correction updates the same request. The description starts with what needs your attention, then has a section per change: what was
built, the evidence per scenario, the reviewer's notes, the assumptions, and the output of your checks.

**Agents can never push**: `git push` is in every agent's deny list. Only the program pushes, only the stage's branch, and only
after you approved the stage. Nothing is merged for you.

## Custom commands

Replace a command line; `{placeholders}` are filled in each argument:

```yaml
forge:
  provider: gitlab
  commands:
    issue_view: ["my-tracker", "show", "{ref}", "--json"]        # prints JSON: number|iid, title, body|description, url|web_url, labels
    mr_create:  ["glab", "mr", "create", "--title", "{title}", "--description", "{body}",
                 "--source-branch", "{branch}", "--target-branch", "{base}", "--yes", "--assignee", "@me"]
    mr_update:  ["glab", "mr", "update", "{number}", "--description", "{body}"]
```

Placeholders: `{title}`, `{body}`, `{body_file}`, `{base}`, `{branch}`; for an update `{url}`, `{number}`, `{body}`, `{body_file}`.
A custom `mr_create` is used exactly as written (`draft:` no longer adds `--draft`).

## Not verified here

The default command lines follow the documented options of `gh` and `glab`, and the tests run them against a fake CLI and a local
remote, **not** against a live GitHub or GitLab. If one fails, nothing is lost: the branch is there, and semiPilot says so.

For a single change run by hand there are `semipilot intake` and `semipilot mr` ([cli.md](cli.md#single-steps)).
