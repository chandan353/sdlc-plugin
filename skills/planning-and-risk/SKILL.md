---
name: planning-and-risk
description: Plan a change before any code is edited - read the involved code, set the narrowest scope and protected paths, make acceptance criteria testable, and classify the risk tier. Use in the plan or root-cause step of a workflow, or when asked how risky a change is.
---

# Planning and risk

No source edits while planning; only `.sdlc/` files change.

1. Read the requirement, then the code involved, its tests and related requirements (`sdlc list`). Read
   `.sdlc/architecture.md` (Risky areas) and `.sdlc/conventions.md`. For a large or unclear ask use the
   `requirement-analyst` agent.
2. In the requirement file:
   - `scope:` the narrowest globs covering the files to change plus their tests. In a workspace each glob starts with
     the repo folder (`api/src/orders/**`); that decides which repos get a branch and a PR.
   - `protected:` nearby areas that must not change.
   - Acceptance criteria: precise and testable. **Keep the ticket's meaning; never drop or weaken a criterion.** If one
     is impossible or contradictory, escalate (`sdlc escalate <REQ> "<question>"`) instead of rewriting it.
3. Run `sdlc risk <REQ>`. It prints the tier and the files that caused it.
   - `GATE clear`: continue.
   - Exit 3: the tier needs a human approval. Interactively, the workflow's gate asks the user. In a headless
     autopilot run nobody can answer: run `sdlc escalate <REQ> --plan` and stop; a human approves in Jira.
4. If the scope grows later, rerun `sdlc risk`; a higher tier needs approval again.

Show the user the facts for any approval: the criteria, scope and protected paths, scenarios, and the tier with the
files behind it, copied from the files and command output rather than summarised from memory.
