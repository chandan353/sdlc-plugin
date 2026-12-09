# Project manager plugin for Claude Code

A project manager for your team, separate from the SDLC plugin. It keeps a team roster, tracks who is doing what,
tells each person what to do next, creates and assigns Jira tickets, emails a weekly progress report, and
checks each person's daily update (Teams, email, Slack) against Jira and GitHub, with a ranking you can tune.
It works on any git project; when the project also uses the SDLC plugin, it reads its requirements and change log too.

Status: **0.3.0**. Read the [user guide](docs/user-guide.md); shareable copy: [Project Manager Plugin: User Guide](https://claude.ai/code/artifact/bee96da0-2780-469f-bd23-5e41dc36c75f).

## Install

```
/plugin marketplace add appzlogic/sdlc-plugin      # or a local folder: /plugin marketplace add ~/tools/sdlc-plugin
/plugin install pm@appzlogic
```

Codex, Antigravity or Cursor: `python3 pm/core/pm_cli.py skills install` (from the repo root) installs these
skills as `pm-manager`, `pm-team` and so on, separately from the SDLC skills. See
[docs/other-tools.md](../docs/other-tools.md).

## Use

- `/pm:manager` in any Claude Code session, optionally with what you want (`/pm:manager weekly report`).
- `claude --agent pm:project-manager` runs a whole session as the project manager.
- Its skills: **manager** (the role), **team**, **guidance**, **planning**, **reporting**, **daily**.
- The `pm` command (on Claude's PATH while the plugin is on) does the work: `pm team ...`, `pm status`, `pm next`,
  `pm suggest`, `pm assign`, `pm jira create|assign|users|check`, `pm report`, `pm email`, `pm schedule`,
  `pm daily run|show|rank|post|schedule`.

## Layout

| Path | What |
|---|---|
| `skills/`, `agents/project-manager.md` | The skills and the agent |
| `core/pm.py`, `core/pm_cli.py` | Roster, activity, Jira, report, email; the `pm` CLI and hooks |
| `core/daily.py` | Daily fetch (Jira, GitHub, git, Teams, email, Slack), verification and ranking |
| `core/sdlc.py`, `core/workflow.py`, `core/usage.py`, `core/workflows/` | Copies of the SDLC core, used to read `.sdlc/`, git and Jira (`python3 tools/sync_pm_core.py` in the repo root refreshes them) |
| `hooks/hooks.json` | Session context for the agent session; blocks outward actions in autopilot runs |
| `bin/pm` | The `pm` command |

Tests live in the repo root: `python3 -m unittest tests.test_pm tests.test_pm_daily`.
