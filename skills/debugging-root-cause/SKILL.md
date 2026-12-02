---
name: debugging-root-cause
description: Reproduce a bug and find its root cause before changing code - exact reproduction, evidence from logs and history, the faulty line and why. Use in the reproduce and root-cause steps of the bugfix and hotfix workflows, or when asked why something is broken.
---

# Debugging to the root cause

Fix causes, not symptoms. No source edits until the root cause is written down.

## Reproduce
- Get the exact steps, input and environment. Run them yourself (the request, command or test) and capture the
  actual output. Write steps, expected vs actual and the error under `## Reproduction` in the requirement.
- Can't reproduce it? Say so and ask for what's missing (data, account, environment, version). Don't guess a fix.
- Never open `.env` files to check configuration; use `sdlc env list|check`.

## Find the cause
1. Start from the error: stack trace, log line, failing assertion. Find the first place the state is wrong, not where
   it finally crashes.
2. Narrow it: smallest input that fails, a quick probe test, or `git bisect` between a good and a bad commit.
3. Check history: `git log -L <start>,<end>:<file>`, `git blame`, and `.sdlc/registry.json` for the requirement that
   last delivered the file (`sdlc log <REQ>` shows what it changed).
4. Write `## Root cause`: the file:line, why it is wrong, why it wasn't caught (missing test, edge case), and the
   planned fix. Set the narrowest `scope:`.

## Then
A regression test that fails with the same error as the reproduction comes before the fix. The fix is the smallest
change that removes the cause; refactors and other findings go under Handoff as follow-ups.
