---
name: team
description: Project manager: the team roster. Use to add people to their team, change a person's role, team, areas, Jira id or emails, mark someone inactive, or when the progress report lists commits from unknown emails.
---

# Team roster

- `pm team list` shows the roster (`*` marks the current user). People are matched to work by email.
- Add someone: `pm team add "Full Name" --email x@co.com --role developer|qa|lead|manager|designer|devops
  --team backend --areas payments,api`. With Jira set up it links their Jira user from the email; if that fails, find
  it with `pm jira users <email>` and run `pm team set <handle> --jira-id <id>`.
- If commits come from an email that isn't in the roster (the report lists them), ask whose it is and add it with
  `pm team set <handle> --git-email that@email`.
- For the daily updates, add each person's GitHub login: `pm team set <handle> --github <login>` (and `--slack-id` if
  the team uses Slack and the email lookup can't see it). Teams and email senders are matched by email.
- `pm team set` changes a person; `pm team remove` marks them inactive (history stays); `--delete` removes them.
- To set up a whole team, collect name, email, role, team and areas for each person (a few at a time), show the
  table, confirm, then run the `team add` commands. `.pm/team.json` is committed with the project.
