---
name: reporting
description: Project manager: progress and reviews. Use for who is doing what, the weekly progress report, sending or scheduling the progress email, or a weekly/sprint review of risks, blocked and stale work, and who needs help.
---

# Progress, reports and reviews

- `pm report [--days 7] [--fetch]` writes the report (Markdown and HTML in `.pm/reports/`, not committed) and
  prints it. `--fetch` pulls other people's branches first. Lead with "Needs attention" (blocked, stale, unowned,
  overloaded, idle), then the per-person table. Say what the numbers can't show: they count activity, not how hard or
  valuable the work was, so don't rank people by them.
- `pm email --dry-run` shows who would get it; confirm with the user, then `pm email`. Recipients come from
  `pm.report_to` in `.pm/config.json` (emails, handles, `role:manager`, `team:backend`); empty means every manager
  and lead. SMTP settings live in `pm.smtp_*`; the login comes only from the environment (`SMTP_USER`,
  `SMTP_PASSWORD`). Never ask for or write a password into a file in the repo.
- Weekly: `pm schedule --day mon --hour 9` prints a cron line; with the user's OK, `--install` adds it to this
  machine's crontab. Tell them the secrets go in `~/.config/pm/pm.env` (chmod 600) and the machine must be on.

## Reviews
For a weekly or sprint review, risks across all work, or who needs help: gather `pm report --json --days N`,
and, when the project uses the SDLC plugin, `sdlc list`, `sdlc usage --by req --since N` and the requirement files you discuss. Look for blocked items and who
can unblock them, stale work, people with too much or nothing, work without an owner, ACs that aren't moving,
unusually high token use, and commits from unknown emails. Report the three to five things that need a decision, each
with evidence (ids, dates, counts) and a concrete recommendation (who, what, by when).
