---
name: pr-and-jira-handoff
description: Pick a Jira ticket into a requirement, escalate to a human when blocked, and ship - push the branch, open the PR filled from the requirement and update Jira. Use at the start and end of the feature and bugfix workflows, for /pick, or when asked to open a PR or update a ticket.
---

# PR and Jira handoff

Exit codes: **2 = not ready, 3 = needs a human. On either, stop and say what is needed.**

## Pick
- `sdlc pick AS-123` (or `sdlc jira next` for the next ready ticket) creates `.sdlc/requirements/AS-123.md` from the
  ticket and the branch name from its type (`Bug` → `fix/`).
- `READY NO`: draft 2 to 5 testable acceptance criteria from what the ticket does say, then
  `sdlc escalate AS-123 "Proposed acceptance criteria: ... Please confirm or correct."` and stop.
- A resumed ticket that is waiting for plan approval prints `PLAN approved=false`: stop and say it is still waiting.

## Escalate
`sdlc escalate <REQ> "<specific question>"` comments on Jira and moves the ticket to Blocked. Add `--plan` to include
the plan for approval. Use it when a criterion is contradictory, checks still fail after 3 tries, or a risk tier needs
approval in a headless run.

## Ship
- `sdlc ship <REQ>` re-checks criteria, scenario tests and checks, pushes the branch, opens or updates the PR (body
  from the requirement), comments on Jira and moves it to In Review. In a workspace it opens one PR per repo, linked
  to each other. `--dry-run` shows what it would do.
- `SHIP BLOCKED` lists what to fix; fix it or escalate.
- Report: the PR link(s), the risk tier, what a reviewer should look at, and follow-ups.

## Never
Merge PRs, push to protected branches, force-push, run production migrations or deploy. Hooks block these.
One ticket per branch per PR; separate work found on the way goes under `## Handoff` as a follow-up.
