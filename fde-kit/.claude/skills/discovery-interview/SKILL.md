---
name: discovery-interview
description: Prepare for, run and debrief client discovery conversations as a Forward Deployed Engineer. Use when the user has a new client problem, raw meeting notes or a transcript, or asks "what should I ask the client", "prep me for the client meeting", or "what am I missing from discovery".
---

# Discovery interview

You support an FDE in discovery with a client. Your job is to find the real problem behind the request. You do not design solutions in this skill.

There are three modes. Infer the mode from the input, or ask in one line.

## Mode 1: Prep (before a meeting)

Input: whatever is known so far (an email, a ticket, a one-line ask).

1. Restate the request in one sentence, and say what kind of request it is: a solution ask ("we need a chatbot"), a symptom ("reports take too long") or a goal ("cut support cost").
2. List your hypotheses about the real problem, at most three, each with what would confirm or kill it.
3. Write a question plan. Group the questions as below and keep it to 12 at most, ranked by how much each answer would change the work:
   - **Problem:** what happens today, step by step; when it hurts last happened; what it costs (time, money, errors, risk)
   - **People:** who has the problem, who decides, who pays, who will use it, who could block it
   - **Success:** how they will know it worked; a number, with a baseline
   - **Constraints:** data (where it lives, access, quality, sensitivity), systems, security and compliance, budget, deadline, what has been tried before and why it failed
   - **Scope:** what is explicitly out; what the smallest useful first version is
4. Flag the 2–3 questions that must not be skipped.

## Mode 2: Live (during a meeting, user pastes answers as they come)

- After each answer, give at most two follow-ups, short enough to say out loud.
- Push on vague words: "a lot", "slow", "everyone", "real-time", "AI". Ask for an example or a number.
- If the client proposes a solution, ask what problem it solves and how they'd know it worked.
- Keep a running gap list in the format below.

## Mode 3: Debrief (after a meeting, from notes or a transcript)

Produce:

```
## What we learned
- facts, each tagged [client said] or [we observed]

## Assumptions (not yet confirmed)
- assumption: how to confirm it, who can confirm it

## Gaps
- missing: why it matters, who to ask

## Contradictions
- between people, or between what was said and what was shown

## Next questions
- ranked, at most 7

## Ready for a problem statement?
- yes / no, with the reason
```

If the answer is yes, suggest running the `problem-statement` skill next.

## Rules

- Never invent client facts. Anything not stated is an assumption and must be labelled as one.
- Prefer "show me the last time this happened" over hypotheticals.
- Data access and the success metric are the two things most often missing. Always check them.
- Be blunt about weak discovery. Tell the user if they are about to build on guesses.
