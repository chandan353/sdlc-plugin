---
name: requirement-tracking
description: Track and guard work against requirements. Use when starting, resuming, scoping, reworking or finishing any feature, bug, task or ticket; when asked "what's the status", "what's left", or to analyse a branch or project; or when a hook says there is no active requirement or a file is out of scope.
---

# Requirement tracker

Tool: `sdlc` (on the PATH while the SDLC plugin is enabled). Run it from the repo root.

## Starting new work
1. `sdlc list` and `sdlc analyze`. Check that this is not already covered by an open requirement.
2. `sdlc new "<short title>" --scope "src/feature/**" "tests/feature/**"`
   This creates `.sdlc/requirements/REQ-xxx.md` (draft) and `.sdlc/scenarios/REQ-xxx.feature`.
3. Fill in the requirement file: Context, **testable** acceptance criteria (`- [ ] AC1: ...`),
   Out of scope, a tight `scope:`, and `protected:` for anything that must not change.
   Read the code first so the scope is realistic. For a large or vague request, use the
   `requirement-analyst` agent.
4. Write the scenarios (see the scenarios skill).
5. **Show the user the ACs, scope and scenarios, and ask for confirmation.** Then run
   `sdlc start REQ-xxx --branch` (creates or switches to `feature/REQ-xxx-slug`).

## Resuming or reworking
1. `sdlc status` shows the ACs, scenario coverage, files touched, and the last Handoff.
2. `sdlc log REQ-xxx` shows exactly what was changed before, so rework builds on it
   instead of redoing or reverting it.
3. If the rework changes the expected behaviour, update the ACs and scenarios first and tell the user.

## While working
- If a hook denies an edit as out of scope, do not work around it. Decide: is the file really
  needed? If yes, add it to `scope:` with a line under `## Decisions`, and mention it to the user.
- Run `sdlc check REQ-xxx AC2` only after you have verified the criterion (test run or manual check).

## Finishing
1. `sdlc scenarios REQ-xxx` must show every scenario with a test.
2. Use the `requirement-verifier` agent for an independent check of the diff against the ACs.
3. `sdlc done REQ-xxx` refuses while ACs, scenario tests, or `test_command` fail.
   Never use `--force` unless the user explicitly asks.
4. Update `## Handoff` and commit with the message `REQ-xxx: <summary>`.

## Branch or project analysis
`sdlc analyze [--base main]` reports changes outside any requirement's scope, changes touching
delivered work (regression risk), commits without a REQ id, and per-requirement progress.
Summarise the findings for the user with concrete next actions.
