# Project manager plugin: design

Decided 2026-10-17/18 with Chandan: a project manager that tracks people and their work, starts by adding people to
their teams, creates and assigns Jira tickets, guides people, and emails weekly progress; **a separate plugin from
SDLC, built from skills**.

- **Plugin:** `pm` in the same marketplace as `sdlc`, installed on its own. Skills `manager` (role and routing,
  `/pm:manager`), `team`, `guidance`, `planning`, `reporting`; agent `project-manager` (`claude --agent
  pm:project-manager`) preloads them. CLI `pm` (`core/pm_cli.py`).
- **Data:** `.pm/team.json` (committed roster: handle, name, email, extra git emails, Jira id, role, team, areas),
  `.pm/config.json` (`pm` settings, optional `jira`), `.pm/reports/` (gitignored, holds people data). It never
  creates `.sdlc/`, so the SDLC guards don't switch on in a project that only uses the PM.
- **Reading SDLC data:** an installed plugin can't import another plugin's files, so `core/` carries copies of the
  SDLC core (`tools/sync_pm_core.py`; a test fails while they differ). Requirement `owner:` may be a handle, email or
  Jira id; log and usage events carry `user` (git email).
- **Activity:** git log on all branches of every repo (workspace aware), Jira open and recently done issues per
  assignee, and SDLC requirements, ACs ticked, PRs shipped and tokens. Flags: blocked, stale, no owner, overloaded,
  idle, unknown commit emails. No lines of code, and the weekly report has no ranking.
- **Guardrails:** outward actions (create, assign, roster changes, email) only after the user confirms; the plugin's
  PreToolUse hook denies them under `SDLC_AUTOPILOT`. SMTP and Jira secrets only from the environment.
- **Weekly email:** stdlib smtplib (HTML + text); `pm schedule --install` writes a cron line that runs `pm_cli.py`
  directly, no Claude session needed.
- **Daily updates (0.2.0, 2026-10-21):** asked for by Chandan: fetch per person from Jira, GitHub and messages,
  analyse, verify, rank. `core/daily.py`: Jira events by whoever did them (changelog, comments, worklogs), GitHub
  commits, PRs and reviews over REST, local git on all branches; messages from Teams (Graph, app-only), email (IMAP,
  read-only), Slack, or `pm daily post`. Chandan chose Teams and email. A message for day D is verified against
  evidence from the previous workday through D; claims are verified by named tickets, PRs or commits, or "likely" by
  word overlap; unreported work is listed. The score is a weighted, capped count with its breakdown always shown;
  weights in `daily.weights`. Deterministic in the script; the agent's `daily` skill adds judgement on the ✗ lines.
- **Later:** per-person emails, sprint velocity from Jira boards.
