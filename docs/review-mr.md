# Reviewing a merge request

`/semipilot-review <url>` in Claude Code, or `semipilot review-mr <url>` in a terminal, reviews any open GitHub pull request
or GitLab merge request: a colleague's, one written by hand, or one semiPilot opened. It is the same reviewer semiPilot runs
after every build, pointed at a request.

```
You: /semipilot-review https://gitlab.com/acme/shop/-/merge_requests/42
AI:  Which model should review it?
       ▸ opus      the strongest: catches the most, slowest and most expensive
         sonnet    strong and cheaper: a good default for most requests
         haiku     fast and cheap: small requests, or a first look
You: sonnet
AI:  Reviewing with sonnet. It takes a few minutes.
     …
     ## Review: Add order export
     Verdict: needs changes · model sonnet · $0.41
     Read first: 1. src/export/csv.ts:40 — the user id comes from the request body …
     Findings: | blocker | src/export/csv.ts:40 | anyone can export another customer's orders | … |
     Post this as a comment on the request, or keep it here?
```

## What it does

1. Reads the request (title, description, the whole diff) with `gh` or `glab`, already logged in. No token is read or stored.
2. When the request belongs to this repository, it checks the request's head out into a throwaway worktree, so the reviewer
   reads the code around every change. Otherwise it reviews the diff alone and says so under **Limits of this review**.
3. One read-only agent call with the model you chose grades the change against the rubric (does what it says, honest tests,
   boundaries, simplicity, failure handling, security and data, readability, assumptions), lists findings with file and line,
   and the places to read first. When the request changes an OpenSpec change folder, those specs are its requirements.
4. Saves the review in `.semipilot/runs/mr-review/` (Markdown and JSON, with the model and the cost).
5. Posts it as a comment on the request only when you say so: `semipilot review-mr --post <url>`. Claude Code asks you to allow
   that every time.

## The model

You choose it every time; nothing picks one silently. `semipilot models` lists what your agent CLI offers: Claude Code's
`opus`, `sonnet` and `haiku`, or the `--model` choices of Copilot CLI's help. Models you name in `.semipilot/config.yaml`
(under `models:`, or a list under `review.models`) are added. Any other name your CLI accepts works too.

```yaml
review:
  models: [claude-opus-5-5, gpt-5]   # added to the list you choose from
```

## Limits

- Only open requests. A draft is reviewed and marked as one.
- A diff larger than 400 kB is reviewed from its first part, and the review says so.
- The verdict is advice. It cannot approve or merge anything, and it does not replace reading the code.
