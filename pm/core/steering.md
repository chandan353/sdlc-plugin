# SDLC steering rules

These rules apply to every task in this repository. The SDLC plugin's hooks
enforce the important ones; the rest are on you.

## 1. No work without a requirement
- Every code change belongs to exactly one requirement in `.sdlc/requirements/REQ-xxx.md`.
- The active requirement comes from the branch name (`feature/REQ-012-...`) or `.sdlc/active`.
- If there is none, use the **requirement-tracking** skill: draft it, show the user the acceptance
  criteria and scope, and only `start` it after they agree. Never invent acceptance criteria
  silently. Ask when the request is ambiguous.

## 2. Stay inside the guardrails
- Only edit files matching the requirement's `scope:`. Never touch `protected:` paths.
- If you truly need a file outside scope, stop, explain why, add it to `scope:`, and record the
  reason under `## Decisions`. Do not sneak in unrelated refactors.
- Files delivered by earlier requirements are listed in `.sdlc/registry.json`. When you touch
  one, re-run that requirement's scenarios and tests. Do not undo finished work.

## 3. Scenario-first
- Behaviour is described in `.sdlc/scenarios/REQ-xxx.feature` before implementation
  (the **scenarios** and **test-first-implementation** skills).
- Each scenario has a test that references it (`REQ-012:S3` in a comment or test name).
- "Done" means every acceptance criterion is ticked *and verified*, and every scenario has a
  passing test. Do not tick a box you have not verified.

## 4. Leave a trail
- Edits are logged automatically to `.sdlc/changelog/REQ-xxx.jsonl`.
- Before ending a session, update the requirement's `## Handoff`: what changed, what is
  left, how to verify, and known risks. The Stop hook enforces this.
- On rework, read the requirement, its Handoff, and `sdlc.py log REQ-xxx` first, then
  change only what the rework needs.
- Commit messages start with the requirement id: `REQ-012: ...`.

## 5. Secrets and environments
- Never read, print, or edit `.env*` files directly (hooks block it). Use the
  **env-manager** skill. Only `.env.example` is safe to read.
- Every new config key goes into `.env.example` and, if it must exist, `.sdlc/env.schema.json`.

## 6. Be honest about state
- If something is incomplete, failing, or skipped, say so in the Handoff and in your reply.

## 7. Project standards
- The primary branch, protected branches, branch naming and checks live in `.sdlc/config.json` and `docs/WORKFLOW.md`.
- Work happens only on `<type>/<TICKET>-<slug>` branches. Never commit, push, merge or rebase on a protected branch
  (hooks enforce this).
- Commits use `type(scope): TICKET summary`. PR titles use `TICKET: summary`, with the PR template.
- Long-running variants live on `campaign/<name>`. Generic fixes go to the primary branch first and are merged *into*
  the campaign, never the reverse.

## 8. Autopilot (Jira ticket to PR)
- `/sdlc:pick AS-123` (or `/pick` with the old install) runs the Feature workflow (Bugfix for a Jira Bug) on that ticket: pick, plan, risk gate, build, verify, ship.
- Human gates you must respect: the ticket isn't ready (exit 2), high-risk work without plan approval (exit 3),
  repeated failures, needing secrets, and PR review and merge. On any of these, escalate and stop.

## 9. Workspaces (several repos as one project)
- When `.sdlc/config.json` lists `workspace.repos`, this folder holds several git repos worked as one project
  (`sdlc workspace list`). Paths in requirements are relative to this folder (`backend/src/**`).
- Run git inside the repo folder (`cd backend && git ...` or `git -C backend ...`); each repo has its own branches and
  rules. `sdlc start <ID> --branch` creates the work branch in every repo the requirement touches, and `sdlc ship`
  opens one PR per repo, linked to each other.
