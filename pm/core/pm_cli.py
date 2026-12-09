#!/usr/bin/env python3
"""`pm`: the project manager plugin's command line and hooks. Standard library only.

CLI:   pm <command> ...                (the plugin's bin/pm; run with -h for help)
Hooks: python3 core/pm_cli.py hook <session|pre>   (stdin = hook JSON)
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def project_root():
    """Nearest folder with .pm/ or .sdlc/ (a workspace parent above several repos); else sdlc.py's git-based default."""
    d = os.getcwd()
    while True:
        if os.path.isdir(os.path.join(d, ".pm")) or os.path.isdir(os.path.join(d, ".sdlc")):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


if not os.environ.get("CLAUDE_PROJECT_DIR") and project_root():
    os.environ["CLAUDE_PROJECT_DIR"] = project_root()

import sdlc as k   # noqa: E402  (a copy of the SDLC core, used to read .sdlc/, git and Jira)
import pm          # noqa: E402
import daily       # noqa: E402

_sdlc_config = k.config


def config():
    """SDLC config (defaults when there is no .sdlc/), with .pm/config.json's `jira` on top."""
    cfg = _sdlc_config()
    j = (k.read_json(pm.pm_config_path(k), {}).get("jira") or {})
    cfg["jira"] = {**cfg["jira"], **{x: v for x, v in j.items() if v}}
    return cfg


k.config = config


def hook(kind):
    try:
        data = json.load(sys.stdin)
    except Exception:
        data = {}
    try:
        if kind == "session":
            if (data.get("agent_type") or "").endswith("project-manager"):
                print(pm.session_context(k))
        elif kind == "pre":
            cmd = (data.get("tool_input") or {}).get("command", "")
            if (os.environ.get("SDLC_AUTOPILOT") and "--dry-run" not in cmd and re.search(
                    r"(^|[\s;&|(])pm\s+(jira\s+(create|assign)|email|assign|schedule|team\s+(add|set|remove)|daily\s+schedule"
                    r"|daily\s+run\b[^;&|]*--email)\b", cmd)):
                print(json.dumps({"hookSpecificOutput": {
                    "hookEventName": "PreToolUse", "permissionDecision": "deny",
                    "permissionDecisionReason": "Creating or assigning Jira tickets, changing the team and sending the "
                                                "progress email need a person to confirm, so they don't run in "
                                                "autopilot. Note it in your report instead."}}))
    except Exception as e:      # a bug in a hook must never wedge the session
        print(f"pm hook {kind} error: {e}", file=sys.stderr)


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "hook":
        return hook(sys.argv[2])
    p = argparse.ArgumentParser(prog="pm", description="Project manager: team roster, who is doing what, Jira tickets "
                                                       "and assignment, weekly progress email, daily updates with verification and ranking.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create .pm/config.json and keep reports out of git").set_defaults(
        fn=lambda a: (pm.init(k), print(f"Initialised .pm/ in {k.ROOT}; settings in .pm/config.json")))

    s = sub.add_parser("team", help="the team roster: list | add NAME | set WHO | remove WHO | whoami")
    s.add_argument("action", choices=["list", "add", "set", "remove", "whoami"])
    s.add_argument("who", nargs="?", help="add: full name; set/remove: handle, name or email")
    s.add_argument("--email")
    s.add_argument("--role", choices=["manager", "lead", "developer", "qa", "designer", "devops", "other"])
    s.add_argument("--team", help="team name, e.g. backend")
    s.add_argument("--areas", help="comma-separated focus areas, e.g. payments,api")
    s.add_argument("--git-email", dest="git_email", help="other commit emails, comma-separated")
    s.add_argument("--jira-id", dest="jira_id", help="Jira accountId (Cloud) or username (Server); found from --email if Jira is set up")
    s.add_argument("--handle", help="add: short id (default: first name)")
    s.add_argument("--name", dest="who_name", help="set: change the display name")
    s.add_argument("--active", action="store_true", help="set: mark an inactive person active again")
    s.add_argument("--delete", action="store_true", help="remove: delete instead of marking inactive")
    s.add_argument("--github", help="GitHub login")
    s.add_argument("--slack-id", dest="slack_id", help="Slack member id (found from the email when not set)")
    s.add_argument("--no-jira", dest="no_jira", action="store_true")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=lambda a: pm.cmd_team(k, a))

    s = sub.add_parser("daily", help="daily updates: run | show | rank | post TEXT | schedule")
    s.add_argument("action", choices=["run", "show", "rank", "post", "schedule"])
    s.add_argument("text", nargs="?", help="post: the update text, or - for stdin")
    s.add_argument("--date", help="YYYY-MM-DD, today (default) or yesterday")
    s.add_argument("--days", type=int, help="rank: window in days (default 7)")
    s.add_argument("--as", dest="as_who", help="post: record the update for someone else")
    s.add_argument("--no-jira", dest="no_jira", action="store_true")
    s.add_argument("--no-github", dest="no_github", action="store_true")
    s.add_argument("--no-messages", dest="no_messages", action="store_true")
    s.add_argument("--fetch", action="store_true", help="git fetch every repo first")
    s.add_argument("--email", action="store_true", help="run: email the day's report")
    s.add_argument("--to", action="append", help="email recipient, handle, role:manager or team:NAME (repeatable)")
    s.add_argument("--dry-run", dest="dry_run", action="store_true")
    s.add_argument("--hour", type=int, help="schedule: hour 0-23 (default 19)")
    s.add_argument("--install", action="store_true")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=lambda a: daily.cmd(k, a))

    for name, hlp in (("status", "each person's open work and what needs attention"),
                      ("report", "progress report for a period (Markdown + HTML in .pm/reports/)"),
                      ("email", "send the progress report by email"),
                      ("assign", "give a requirement or Jira ticket an owner: assign ID PERSON"),
                      ("next", "what a person should do next (default: you)"),
                      ("suggest", "who could take a ticket or requirement"),
                      ("schedule", "weekly email from cron")):
        s = sub.add_parser(name, help=hlp)
        s.set_defaults(fn=lambda a: pm.cmd_pm(k, a), action=name)
        if name in ("assign", "next", "suggest"):
            s.add_argument("target", nargs="?", help="REQ-ID or Jira key (next: a person)")
        if name == "assign":
            s.add_argument("who", nargs="?")
        s.add_argument("--no-jira", dest="no_jira", action="store_true")
        s.add_argument("--json", action="store_true")
        s.add_argument("--fetch", action="store_true", help="git fetch every repo first so other people's branches count")
        s.add_argument("--days", type=int, help="period in days (default pm.report_days, 7)")
        s.add_argument("--to", action="append", help="email: recipient, handle, role:manager or team:NAME (repeatable)")
        s.add_argument("--dry-run", dest="dry_run", action="store_true")
        s.add_argument("--day", help="schedule: mon..sun (default mon)")
        s.add_argument("--hour", type=int, default=9, help="schedule: hour 0-23 (default 9)")
        s.add_argument("--install", action="store_true", help="schedule: add the line to this machine's crontab")

    s = sub.add_parser("jira", help="Jira: check | users QUERY | create SUMMARY | assign KEY [PERSON]")
    s.add_argument("action", choices=["check", "users", "create", "assign"])
    s.add_argument("arg", nargs="?")
    s.add_argument("text", nargs="?")
    s.add_argument("--type", default="Task", help="create: issue type (Story, Bug, Task, ...)")
    s.add_argument("--description", help="create: description text, or - to read stdin")
    s.add_argument("--assignee", help="create: a person from the team roster")
    s.add_argument("--label", action="append", help="create: label (repeatable)")
    s.add_argument("--priority")
    s.add_argument("--parent", help="create: parent issue key")
    s.set_defaults(fn=lambda a: pm.cmd_jira(k, a))
    import portable
    portable.add_parser(sub, lambda: k.ROOT)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
