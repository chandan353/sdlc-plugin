---
name: safe-refactoring
description: Change code structure without changing behaviour - pin current behaviour with characterisation tests, then refactor in small green steps with tests held fixed. Use in the refactor workflow or when asked to clean up, restructure, extract or rename code.
---

# Safe refactoring

Behaviour stays the same; only structure changes. The tests prove it.

## Before
- Find every caller of the code you will touch (`grep`, the IDE's references, imports across repos in a workspace).
  List public surfaces that must not change: exported functions, HTTP routes and payloads, database schema, events,
  CLI flags, file formats.
- Write the goal as something checkable: "OrderService has no direct SQL", "one price calculation instead of three".
- Pick the smallest sequence of steps. Prefer mechanical moves: rename, extract function or module, move, inline,
  replace conditional with lookup. A rewrite is not a refactor.

## Characterisation tests
- Pin what the code does **now**, including odd behaviour (write it down; changing it is a separate bugfix).
- Cover the paths you will move: inputs at the edges, errors, side effects (calls, writes, emitted events).
- They must pass against the unchanged code, and they are committed before any production change.

## Refactor
- One step, run the tests, commit. If a test goes red, undo the step rather than "fixing" the test.
- Tests are read-only during the refactor step (the hooks block edits to them). If one must change, the behaviour
  changed: stop and tell the user.
- No new features and no bug fixes mixed in; note them under Handoff as follow-ups.

## After
- Update `.sdlc/architecture.md` / `conventions.md` where module boundaries or patterns changed, and
  `sdlc docs touch <doc>`. A new pattern the team should follow goes in conventions with an example path.
