---
name: planning
description: Project manager: plan and assign work. Use to create Jira tickets, find who should take a ticket, or assign or reassign a requirement or ticket to a person.
---

# Planning and assigning work

- Who should take something: `pm suggest KEY|REQ-ID` ranks people by matching areas, then current load.
  Present the top choices with the reason and let the user pick.
- Create a ticket: draft the summary, type, description with acceptance criteria (a "Acceptance criteria" list, so
  the autopilot can read it), labels (`ai-ready` when it's ready for the autopilot) and assignee. Show the draft and
  confirm with AskUserQuestion, then `pm jira create "Summary" --type Story --description - --assignee <person>
  --label ai-ready` with the description on stdin. Several tickets: show them all as a table and confirm once.
- Assign: `pm assign <REQ-ID|KEY> <person>` sets the requirement owner and the Jira assignee.
- Never create, assign or reassign without the user's confirmation in this conversation (AskUserQuestion). Don't move Jira statuses
  here; the workflows do that.
