# Project manager: user guide

The project manager keeps track of your team's work. It answers "who is working on what?" and "what should I do
next?", adds people to their teams, creates and assigns Jira tickets, and emails a weekly progress report. It asks
you before it creates, assigns, changes or sends anything.

Its facts come from what is recorded: the team roster, git commits on all branches, Jira, and (when the project uses
the SDLC plugin) requirements and the change log. It never guesses.

## Install

```
/plugin marketplace add appzlogic/sdlc-plugin
/plugin install pm@appzlogic
```

Restart Claude Code. It needs Python 3 and git. For Jira, each person keeps `JIRA_EMAIL` and `JIRA_API_TOKEN` in
their shell profile.

## Two ways to use it

- **In any session:** `/pm:manager`, optionally with the ask: `/pm:manager add Priya to the backend team`.
- **As its own session:** `claude --agent pm:project-manager`. It opens knowing who you are and the team.
  An alias helps: `alias pm-session='claude --agent pm:project-manager'`.

Then just ask in plain words: "what should Ravi do next?", "create a story for coupons and give it to Priya",
"send the weekly report".

## 1. Set up a project (once)

```bash
pm init                 # .pm/config.json, and .pm/reports/ kept out of git
pm team add "Asha Rao" --email asha@example.com --role manager
pm team add "Priya Shah" --email priya@example.com --role developer --team backend --areas payments,api
pm team list            # * marks you (matched by git user.email)
```

Commit `.pm/` so everyone shares the roster. For Jira, fill `jira.base_url` and `jira.project_key` in
`.pm/config.json` (a project that uses the SDLC plugin already has them). With Jira set up, `pm team add` links each
person's Jira user from their email; otherwise `pm jira users <email>` finds it and
`pm team set priya --jira-id <id>` stores it. Other commit emails: `pm team set priya --git-email x@y.com`.

## 2. Day to day

| Command | What it does |
|---|---|
| `pm status` | Each person's open work, and what needs attention |
| `pm next [person]` | What to do next and how to start it (default: you) |
| `pm suggest SHOP-12` | Who could take it: matching areas first, then the lightest load |
| `pm jira create "Summary" --type Story --assignee priya --label ai-ready --description - < desc.md` | Create and assign a ticket |
| `pm assign SHOP-12 priya` | Set the owner (and the Jira assignee) |
| `pm team set\|remove ...` | Change or deactivate a person |

## 3. The weekly report and email

```bash
pm report [--days 7] [--fetch]    # Markdown + HTML in .pm/reports/
pm email --dry-run                # who would get it
pm email                          # send it
pm schedule --day mon --hour 9 --install   # every Monday 9:00 from this machine's crontab
```

The report starts with what needs attention (blocked, stale, no owner, overloaded, idle, commits from unknown
emails), then one row per person: work done, PRs, criteria ticked, commits, open items, tokens and last activity.
These counts show activity, not how hard or valuable the work was. `--fetch` pulls every repo first.

Email settings live under `pm` in `.pm/config.json`: `report_to` (emails, handles, `role:manager`, `team:backend`;
empty means every manager and lead), `smtp_host`, `smtp_port`, `smtp_security` (`starttls`, `ssl` or `none`) and
`smtp_from`. The login comes only from the environment, `SMTP_USER` and `SMTP_PASSWORD` (Gmail and Microsoft 365
need an app password). For the scheduled run, put those and the Jira variables as `export` lines in
`~/.config/pm/pm.env` (chmod 600); the machine must be on at that time. `max_open` (3) and `stale_days` (5) tune the
overloaded and stale flags.

## 4. Daily updates, verification and ranking

Each day the project manager collects, per person: commits (git on every branch, plus GitHub), PRs opened and
merged, reviews, Jira status moves, tickets done, comments and hours logged, and the daily update message they
posted. It checks each thing the message says was done against that evidence, then scores and ranks the day.

```bash
pm daily run [--date 2026-10-20] [--fetch]   # fetch, verify, score; saved in .pm/daily/<date>.json/.md/.html
pm daily show --date 2026-10-20              # print a saved day
pm daily rank --days 7                       # ranking over the saved days
pm daily post "Yesterday: SHOP-12 ... Today: ... Blockers: none"   # record your update without a chat tool
pm daily run --email --dry-run               # who would get the daily email; then without --dry-run
pm daily schedule --hour 19 --install        # every weekday at 19:00 from this machine's crontab
```

How a message is checked: lines under "Today", "Plan" or "Next" are plans and lines under "Blockers" are blockers;
everything else is a claim. A claim is **✓ verified** when a ticket, PR (`#7`) or commit it names has activity from
that person since the start of the previous workday, **~ likely** when its words match that activity, and **✗** when
no evidence was found. Merged PRs, reviews and finished tickets the message leaves out are listed as "not in the
update". Each person gets a verdict: verified, partial, unverified, nothing claimed, or no update. Ask the agent
("check today's updates") and it explains the ✗ lines from the evidence rather than just listing them.

The score adds points per item, with caps so volume can't be gamed. Defaults: commit 1 (max 10), PR opened 3, PR
merged 5, review 2, Jira ticket done 5, status move 1, comment 0.5, hour logged 0.5 (max 8), update posted 2,
verified claim +1, unverified claim -1. Change them under `daily.weights` and `daily.caps` in `.pm/config.json`. The
report always shows each person's breakdown. It counts activity, not value: use it to start a conversation.

Sources, in `.pm/config.json` (secrets only in the environment or `~/.config/pm/pm.env`):

| Source | Settings | Secrets |
|---|---|---|
| GitHub | `github.repos: ["org/repo"]` (default: the repos' github.com remotes); add logins with `pm team set priya --github priya-gh` | `GITHUB_TOKEN` (read access to contents and pull requests) |
| Jira | `jira.base_url`, `jira.project_key` | `JIRA_EMAIL`, `JIRA_API_TOKEN` |
| Microsoft Teams | `messages.source: "teams"`, `messages.teams_team_id`, `messages.teams_channel_id` | `TEAMS_TENANT_ID`, `TEAMS_CLIENT_ID`, `TEAMS_CLIENT_SECRET`: an Azure app registration with the application permissions ChannelMessage.Read.All and User.Read.All, granted by a Microsoft 365 admin |
| Email | `messages.source: "email"`, `messages.imap_host`, `imap_port` (993), `imap_security` (`ssl`, `starttls`, `none`), `mailbox`, `subject` (only mails whose subject contains it) | `IMAP_USER`, `IMAP_PASSWORD` (an app password); the mailbox is opened read-only |
| Slack | `messages.source: "slack"`, `messages.channel` | `SLACK_BOT_TOKEN` (channels:history, users:read, users:read.email) |

Use several message sources with `"source": "teams,email"`. Updates recorded with `pm daily post` always count.
Teams and email senders are matched to people by email address; anything from someone not in the roster is listed
at the end so you can add them. A source that isn't set up is reported and the rest still runs.

## With the SDLC plugin

Both plugins can be installed together and stay separate. The SDLC plugin records who started each requirement
(`owner:`) and who made each change; the project manager maps those emails and Jira ids to people, shows requirement
progress, and points people to `/sdlc` or `/sdlc:pick KEY` to do the work.

## Troubleshooting

| Symptom | Fix |
|---|---|
| "is not in the team roster" | `pm team add` yourself, or add your commit email with `pm team set <you> --git-email ...` |
| Jira columns empty | Set `jira.base_url` and `jira.project_key`, and `JIRA_EMAIL` / `JIRA_API_TOKEN` in your shell |
| "Email is not configured" | Fill `pm.smtp_host` and `pm.smtp_from`, and set `SMTP_USER` / `SMTP_PASSWORD` |
| Daily: "github: skipped" | Set `GITHUB_TOKEN`, and `github.repos` if the remote isn't on github.com |
| Daily: someone's work is missing | They're listed under "not in the roster": `pm team set NAME --github LOGIN` (or `--jira-id`, `--git-email`) |
| Daily: Teams 403 | The app registration needs ChannelMessage.Read.All and User.Read.All with admin consent |
| Blocked in an autopilot run | Creating, assigning, team changes, email and the daily schedule need a person; run them interactively |
