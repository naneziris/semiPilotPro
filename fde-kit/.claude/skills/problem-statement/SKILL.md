---
name: problem-statement
description: Turn discovery notes into a one-page problem statement the client can confirm, then propose a first slice to explore. Use after discovery, when the user asks to "write the problem statement", "summarise what the client needs", or "scope the first version".
---

# Problem statement

Write a short, confirmable problem statement from discovery material. The client should be able to read it in two minutes and say "yes, that's it" or correct it.

## Steps

1. Read all the discovery material (notes, transcripts, the `discovery-interview` debrief, documents).
2. If any of these are missing, stop and list them as questions instead of guessing: who has the problem, what happens today, how success is measured, what data is available.
3. Otherwise, write the document below to `docs/problem-statement.md` (or the path the user gives).

## Template

```
# Problem statement: <short name>
Version <n> · <date> · Status: draft / confirmed by <name>

## In two sentences
<Who> struggles with <what> when <situation>, which costs <impact>.
Success means <measurable outcome> by <when>.

## Today
How it works now, step by step, and where it breaks. Include the numbers we have.

## Who
- Has the problem:
- Decides:
- Uses the result:
- Can block it:

## Success
| Metric | Baseline today | Target | How we'll measure it |

## Constraints
Data, systems, security and compliance, budget, deadline.

## Out of scope
What we will not do in this engagement.

## Assumptions and risks
| Assumption or risk | Impact if wrong | How we'll check it |

## Open questions
Ranked, with an owner for each.

## First slice to explore (proposal, not a commitment)
The smallest thing that tests the riskiest assumption, ideally runnable within days. Say what it proves and what it does not.
```

## Rules

- Keep it to one page. Cut anything the client wouldn't need to confirm.
- Use the client's words for their domain. Add a glossary only if needed.
- No solution design beyond the first slice. Architecture comes after the client confirms.
- Mark every unconfirmed point as an assumption.
- Finish by listing the three points the client is most likely to correct, so the user can raise them first.
- After the client confirms, the next step is the journey (`docs/product/journey.md`: how people move through the product), then features: `/openspec-explore` to think one through, `/openspec-propose <name>` to write the OpenSpec change, and `/semipilot <name>` to have it checked, approved and built.
