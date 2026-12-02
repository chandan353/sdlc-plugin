---
name: test-first-implementation
description: Implement a requirement test-first inside its scope, one scenario at a time, committing as you go. Use in the tests, build and fix steps of the feature, bugfix and refactor workflows, or whenever writing code for an active requirement.
---

# Test-first implementation

The loop: **failing test, then the minimum code, then green, then commit.** One scenario at a time.

## Failing tests first
- `sdlc start <REQ> --branch` makes the requirement active and creates or switches to its branch (in a workspace,
  in each repo the scope names).
- For each scenario write a test that references its id (`REQ-012:S1`, or `test_REQ_012_S1_...` in a name).
- Run it and confirm it fails **for the right reason** (the behaviour is missing, not a typo or import error).
  `sdlc scenarios <REQ>` lists scenarios that still have no test.

## Build
- Implement the minimum code to pass one scenario, inside `scope:`. A hook blocks files outside it: if a file is
  truly needed, add it to `scope:` with a reason under `## Decisions`, rerun `sdlc risk <REQ>`, and tell the user.
- Run the existing tests for files listed in `.sdlc/registry.json` that you touched, so earlier requirements stay green.
- Commit as you go: `type(scope): <REQ> summary` (`feat`, `fix`, `refactor`, `test`). Commits only on the work branch.
- Never weaken or delete a test to make it pass, and never mark a criterion done that you haven't verified.

## Environment-specific scenarios
If a scenario needs specific configuration (a feature flag, a sandbox API), document the keys in `.env.example` and
`.sdlc/env.schema.json` and switch with the env-manager skill (`sdlc env use test`). Never hardcode secrets in tests
and never open `.env` files; a human sets real values.
