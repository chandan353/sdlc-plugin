---
name: daily
description: Project manager: daily updates. Use for each person's day from Jira, GitHub and git, checking their daily update message (Teams, email, Slack or `pm daily post`) against that evidence, the daily ranking, or setting up the daily run.
---

# Daily updates, verification and ranking

- `pm daily run [--date YYYY-MM-DD] [--fetch]` fetches the day for every active person: commits (git, all branches,
  plus GitHub), PRs opened and merged, reviews, Jira status moves, tickets done, comments and work logged, and the
  update messages posted that day. It checks each "done" claim in a message against the person's evidence from the
  start of the previous workday, scores the day and ranks people. Saved in `.pm/daily/<date>.json`, `.md`, `.html`
  (not committed). `pm daily show` prints a saved day; `pm daily rank --days 7` ranks over saved days.
- Claim marks: ✓ verified (a ticket, PR or commit it names has activity), ~ likely (its words match that day's
  activity), ✗ no evidence found. "+ not in the update" lists merged PRs, reviews and finished tickets the person
  didn't mention. Verdicts: verified, partial, unverified, nothing claimed, no update.
- Analyse, don't just repeat: read `pm daily run --json` (or the saved JSON). For each ✗ claim, look at the person's
  activity and the ticket (`pm` can't see meetings, design or help given in calls), and say whether it looks like
  missing evidence or a real gap. Point out work done but not reported, people with no update, and anyone in
  "Activity from people not in the roster" (fix with `pm team set PERSON --github LOGIN` or `--jira-id` or `--slack-id`).
- Ranking: the score is a weighted count with caps, set in `.pm/config.json` under `daily.weights` and
  `daily.caps`. Always show the breakdown with the rank, and say that it counts activity, not value: use it to start
  a conversation, never as a verdict on a person.
- Sources live in `.pm/config.json`: `github.repos` (default: the git remotes), `messages.source` (`teams`, `email`,
  `slack`, several as `"teams,email"`, or empty for only `pm daily post`), and their ids. Secrets come only from
  the environment: GITHUB_TOKEN; TEAMS_TENANT_ID, TEAMS_CLIENT_ID, TEAMS_CLIENT_SECRET; IMAP_USER, IMAP_PASSWORD;
  SLACK_BOT_TOKEN; JIRA_EMAIL, JIRA_API_TOKEN. A missing source is reported in the output and the rest still runs.
- `pm daily post "Yesterday: ... Today: ... Blockers: ..."` records the current user's update when the team doesn't
  use a chat source.
- Daily email and schedule: `pm daily run --email --dry-run` shows who would get it; confirm, then send. `pm daily
  schedule [--hour 19]` prints a weekday cron line; with the user's OK, `--install` adds it. Secrets go in
  `~/.config/pm/pm.env` (chmod 600).
