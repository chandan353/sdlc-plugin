---
name: spike-research
description: Run a time-boxed technical spike - frame the question, compare options with evidence, prototype only in throwaway files, and end with a recommendation or ADR. Use in the spike workflow or when asked to research, evaluate, compare or prototype an approach.
---

# Spike research

A spike answers a question so a decision can be made. It produces knowledge, not production code.

## Frame
- The decision it feeds ("which queue for order events"), the options, and what would rule an option out
  (cost, latency, licence, team skills, lock-in). One acceptance criterion per question.
- A time-box. When it runs out, stop and report what is known and what isn't.

## Research
- Evidence over opinion: read the code that would change, official docs, changelogs, issues. Measure when it matters
  (a small benchmark, a query plan, bundle size) and record the command and the numbers.
- Prototypes live only under `.sdlc/spikes/<REQ>/` and are throwaway. No edits to production code or tests.
- Notes go to `.sdlc/spikes/<REQ>.md`:

```markdown
# <question>
## Findings
| Option | Fits because | Rules it out | Evidence |
## Recommendation
<option>, because ... Trade-offs: ... Next steps: ...
```

## Close
- The recommendation names one option, its trade-offs, the risks, and next steps as follow-up requirements.
- A lasting choice becomes an ADR in `.sdlc/decisions/` (copy `0000-template.md`, next number).
- Tick each answered question (`sdlc check <REQ> AC1 ...`); unanswered ones say why under Handoff.
