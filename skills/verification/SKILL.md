---
name: verification
description: Verify a change before it ships - full tests, lint and build with a bounded retry, an independent check against the acceptance criteria, ticking only verified criteria, docs re-verified, and the Handoff. Use in the verify step of any build workflow.
---

# Verification

1. Run the full test suite, lint and build (`sdlc` fills them from config; in a workspace, per touched repo).
   If they fail, fix and retry **at most 3 times**, then `sdlc escalate <REQ> "<what fails and what you tried>"` and stop.
2. Run the `requirement-verifier` agent for an independent check of the diff against each criterion. Fix any NOT MET
   or PARTIAL finding, or escalate if you can't.
3. Tick only criteria you verified (a test run or a check you performed): `sdlc check <REQ> AC1 AC2 ...`.
4. `sdlc scenarios <REQ>` must show a test for every scenario.
5. Docs: if the change altered the architecture, conventions or test setup, update that `.sdlc` doc and run
   `sdlc docs touch <doc>`. The `docs_current` check fails when a path in config `docs_map` changed and its doc wasn't
   re-verified.
6. Write `## Handoff`: what changed, how it was verified (commands and results), risks, follow-ups, new env keys.
   Commit.
