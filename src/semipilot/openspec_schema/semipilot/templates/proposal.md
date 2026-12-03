# Proposal

## Why

<!-- Explain the motivation for this change. What problem does this solve? Why now? -->

## What Changes

<!-- Describe what will change. Be specific about new capabilities, modifications, or removals. -->

## Capabilities

### New Capabilities
<!-- Capabilities being introduced. Name each capability for a cohesive system
     behavior that can own related requirements as the system evolves. Do not name
     implementation tasks or proposal sections. Avoid broad catch-all names. Use
     kebab-case for path segments you introduce (e.g., user-auth or identity/user-auth)
     that follow the project's existing spec organization. Each creates
     specs/<capability-path>/spec.md. -->
- `<capability-path>`: <brief description of what this capability covers>

### Modified Capabilities
<!-- Existing capabilities whose REQUIREMENTS are changing (not just implementation).
     Only list here if spec-level behavior changes. Each needs a delta spec file.
     Use the exact existing path under openspec/specs/. Leave empty if no requirement
     changes. A change with no capabilities at all (pure refactor, tooling, docs)
     must set `skip_specs: true` in its .openspec.yaml - openspec validate rejects
     a zero-delta change without that marker. Do not invent a requirement just to
     satisfy validation. -->
- `<existing-capability-path>`: <what requirement is changing>

## Impact

<!-- Affected code, APIs, dependencies, systems. With a knowledge layer: from `semipilot kb resolve --tags <tags>` -
     modules affected, public contracts at risk, invariants that constrain the change. -->

## Risk

<!-- low | medium | high, then one sentence on what the tests would not catch. Example:
medium — the tests would not catch a slow export on very large order lists. -->

<!-- Optional lines:
Delivery: loop | interactive — <reason; required for interactive on medium risk; interactive is never allowed for high>
Tags: <knowledge-layer tags, overriding the spec domains; `Tags: + billing` adds to them>
Type: feat | fix | refactor | perf | chore
-->
