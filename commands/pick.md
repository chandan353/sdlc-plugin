---
description: Take a Jira ticket from pick to PR through the Feature workflow (Bugfix for a Bug)
argument-hint: <TICKET-KEY | next>
---
Take Jira ticket $ARGUMENTS to a pull request with the SDLC workflow engine.

1. If the argument is `next`, run `sdlc jira next` and use the first ticket it lists.
2. Run `sdlc workflow status --json`.
   - A workflow is running for this ticket: run `sdlc workflow resume` and continue from its card.
   - A different workflow is running: stop and say which one; don't abort it yourself.
   - Otherwise run `sdlc jira get <KEY>` and start the workflow that fits the issue type:
     `sdlc workflow start bugfix --ticket <KEY>` for a Bug, else `sdlc workflow start feature --ticket <KEY>`.
     If `.sdlc/requirements/<KEY>.md` already exists, add `--from auto` to pick up where it left off.
3. Follow each step card to the end, running `sdlc workflow next` after each step. Every reply starts with the
   position line from the card.
4. Exit codes: 2 means not ready and 3 means a human is needed. In an interactive session, ask the gate question the
   card describes. In a headless run (`SDLC_AUTOPILOT=1`, where you can't ask), run `sdlc escalate <KEY> --plan`
   for a plan approval or `sdlc escalate <KEY> "<question>"` otherwise, then stop and report.
