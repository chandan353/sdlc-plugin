"""Project manager plugin: the team roster, who is doing what, Jira ticket creation and assignment, and the weekly
progress email. Standard library only. Separate from the SDLC plugin: it keeps its own data in .pm/ and only reads
what the SDLC plugin writes in .sdlc/ when that exists (sdlc.py, workflow.py and usage.py here are copies of the SDLC
core, used as a library to read it; tools/sync_pm_core.py keeps them current).

Team roster: .pm/team.json, committed with the project so every machine sees the same people:
    {"people": {"priya": {"name": "Priya Shah", "email": "priya@acme.com", "git_emails": ["priya@users.noreply..."],
                          "jira_id": "<accountId on Cloud, username on Server>", "role": "developer",
                          "team": "backend", "areas": ["payments", "api"], "active": true}}}
Settings: .pm/config.json {"pm": {...DEFAULT_PM}, "jira": {...}} (jira falls back to .sdlc/config.json).
Who did what comes from recorded data, never from Claude's memory:
  - git: commits on all branches of the project's repos
  - Jira: issues assigned to the person (open, and done in the period)
  - with the SDLC plugin: requirement `owner:` (a handle, email or Jira id), and the change log and token usage,
    whose events carry the git user.email of whoever ran them
"""
import datetime as dt
import html
import json
import os
import re
import subprocess
import sys

OPEN = ("draft", "active", "blocked", "in-review")
TOOL = "pm"
DEFAULT_PM = {
    "report_to": [],                 # emails, team handles, "role:manager" or "team:backend"; empty = managers + leads
    "report_days": 7,
    "smtp_host": "",                 # or env SMTP_HOST; login only from env SMTP_USER / SMTP_PASSWORD
    "smtp_port": 587,
    "smtp_security": "starttls",     # starttls | ssl | none
    "smtp_from": "",                 # or env SMTP_FROM; default SMTP_USER
    "max_open": 3,                   # more open items than this = overloaded
    "stale_days": 5,                 # an open item idle this long = stale
}


# ------------------------------------------------------------------ roster

def pm_dir(k):
    return os.path.join(k.ROOT, ".pm")


def pm_config_path(k):
    return os.path.join(pm_dir(k), "config.json")


def pm_cfg(k):
    return {**DEFAULT_PM, **(k.read_json(pm_config_path(k), {}).get("pm") or {})}


def init(k):
    """Create .pm/ with a config to fill in and keep reports out of git."""
    if not os.path.exists(pm_config_path(k)):
        import daily
        k.write_json(pm_config_path(k), {"pm": DEFAULT_PM, "jira": {"base_url": "", "project_key": "", "api_version": "3"},
                                         "github": daily.DEFAULT_GITHUB, "messages": daily.DEFAULT_MESSAGES,
                                         "daily": daily.DEFAULT_DAILY})
    gi = os.path.join(k.ROOT, ".gitignore")
    lines = open(gi).read().splitlines() if os.path.exists(gi) else []
    missing = [x for x in (".pm/reports/", ".pm/daily/") if x not in lines]
    if missing:
        with open(gi, "a") as f:
            f.write(("\n" if lines and lines[-1] else "") + "# project manager\n" + "".join(x + "\n" for x in missing))


def team_path(k):
    return os.path.join(pm_dir(k), "team.json")


def load_team(k):
    t = k.read_json(team_path(k), {})
    t.setdefault("people", {})
    return t


def save_team(k, t):
    init(k)
    k.write_json(team_path(k), t)


def handle_for(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower().split()[0] if name.strip() else "x").strip("-") or "x"


def emails_of(p):
    return {e.lower() for e in [p.get("email")] + (p.get("git_emails") or []) if e}


def current_email(k):
    return (os.environ.get("SDLC_USER") or k.sh("git", "config", "user.email") or "").lower()


def by_email(team, email):
    email = (email or "").lower()
    return next((h for h, p in team["people"].items() if email and email in emails_of(p)), None)


def resolve(k, team, who, required=True, fuzzy=True):
    """A handle, name, email, Jira id or 'me' -> handle. fuzzy=False: exact matches only (requirement owners)."""
    if not who:
        return None
    w = who.strip().lower()
    if w == "me":
        h = by_email(team, current_email(k))
        if not h and required:
            sys.exit(f"You ({current_email(k) or 'no git user.email'}) are not in the team roster. "
                     f"Add yourself: `{TOOL} team add \"Your Name\" --email you@company.com`.")
        return h
    people = team["people"]
    for h, p in people.items():
        if w in (h, (p.get("name") or "").lower(), (p.get("jira_id") or "").lower()) or w in emails_of(p):
            return h
    hits = [h for h, p in people.items() if fuzzy and w in (p.get("name") or "").lower()]
    if len(hits) == 1:
        return hits[0]
    if required:
        sys.exit(f"'{who}' is not in the team roster" + (f" (matches: {', '.join(hits)})" if hits else "")
                 + f". See `{TOOL} team list`.")
    return None


def owner_for_current_user(k):
    return by_email(load_team(k), current_email(k))


def session_context(k):
    """SessionStart text for the project-manager agent's own session."""
    team = load_team(k)
    me = by_email(team, current_email(k))
    n = sum(1 for p in team["people"].values() if p.get("active", True))
    who = (f"You are talking to {team['people'][me].get('name')} ({team['people'][me].get('role') or 'no role'})."
           if me else f"The user ({current_email(k) or 'no git user.email'}) is not in the roster yet.")
    return (f"# Project manager session for {os.path.basename(k.ROOT)}\n{who} Team: {n} active people"
            + ("" if n else " (none yet: offer to add the team first)") + ".\n"
            f"Jira: {'configured' if jira_ready(k) else 'not configured or JIRA_API_TOKEN not set'}. "
            f"SDLC plugin data (.sdlc/): {'yes' if os.path.isdir(k.SDLC) else 'no, so work is tracked from git and Jira only'}.\n"
            "Start with `pm status`; use your skills (team, guidance, planning, reporting) for the work.")


# ------------------------------------------------------------------ Jira

def jira_ready(k):
    try:
        return bool(k.jira_cfg()["base_url"] and os.environ.get("JIRA_API_TOKEN"))
    except Exception:
        return False


def jira_users(k, query):
    j = k.jira_cfg()
    if j["api_version"] == "3":
        rows = k.jira_request("GET", "user/search", query={"query": query})
        return [{"id": u.get("accountId"), "name": u.get("displayName", ""), "email": u.get("emailAddress", "")}
                for u in rows if u.get("accountType", "atlassian") == "atlassian"]
    rows = k.jira_request("GET", "user/search", query={"username": query})
    return [{"id": u.get("name") or u.get("key"), "name": u.get("displayName", ""), "email": u.get("emailAddress", "")}
            for u in rows]


def assignee_body(k, jira_id):
    return {"accountId": jira_id} if k.jira_cfg()["api_version"] == "3" else {"name": jira_id}


def jira_create(k, summary, kind="Task", description="", assignee=None, labels=None, priority=None, parent=None):
    j = k.jira_cfg()
    if not j["project_key"]:
        raise k.JiraError("No Jira project: set jira.project_key in .pm/config.json (or JIRA_PROJECT).")
    f = {"project": {"key": j["project_key"]}, "summary": summary, "issuetype": {"name": kind}}
    if description:
        f["description"] = k.md_to_adf(description) if j["api_version"] == "3" else description
    if labels:
        f["labels"] = labels
    if priority:
        f["priority"] = {"name": priority}
    if parent:
        f["parent"] = {"key": parent}
    if assignee:
        f["assignee"] = assignee_body(k, assignee)
    return k.jira_request("POST", "issue", {"fields": f}).get("key")


def jira_assign(k, key, jira_id):
    k.jira_request("PUT", f"issue/{key}/assignee", assignee_body(k, jira_id) if jira_id else
                   ({"accountId": None} if k.jira_cfg()["api_version"] == "3" else {"name": None}))


def jira_issues_for(k, jira_id, days):
    """(open issues, issues done in the last `days`) assigned to a person."""
    who = f'assignee = "{jira_id}"'
    proj = k.jira_cfg()["project_key"]
    scope = f"project = {proj} AND " if proj else ""
    open_ = k.jira_search(f"{scope}{who} AND statusCategory != Done ORDER BY priority DESC", 50)
    done = k.jira_search(f"{scope}{who} AND statusCategory = Done AND resolved >= -{days}d ORDER BY resolved DESC", 50)
    return open_, done


# --------------------------------------------------------------- activity

def parse_ts(s):
    try:
        t = dt.datetime.fromisoformat((s or "").replace("Z", "+00:00"))
        return t if t.tzinfo else t.astimezone()
    except ValueError:
        return None


def repo_dirs(k):
    cfg = k.config()
    return [r["abs"] for r in k.workspace_repos(cfg)] if k.workspace_repos(cfg) else [k.ROOT]


def git_commits(k, days, fetch=False):
    out, seen = [], set()
    for d in repo_dirs(k):
        if fetch:
            k.sh("git", "fetch", "-q", "--all", "--prune", cwd=d)
        raw = k.sh("git", "log", "--all", "--no-merges", f"--since={days}.days",
                   "--format=%H%x1f%ae%x1f%aI%x1f%s", cwd=d, strip=False)
        for line in raw.splitlines():
            parts = line.split("\x1f")
            if len(parts) == 4 and parts[0] not in seen:
                seen.add(parts[0])
                out.append({"hash": parts[0][:9], "email": parts[1].lower(), "ts": parts[2], "subject": parts[3],
                            "repo": os.path.basename(d)})
    return out


def collect(k, days=7, fetch=False, use_jira=True):
    """Everything the report and `pm status` show, per person. Pure data; no formatting."""
    team = load_team(k)
    cfg = pm_cfg(k)
    now = dt.datetime.now().astimezone()
    cutoff = now - dt.timedelta(days=days)
    people = {h: {"handle": h, "name": p.get("name", h), "role": p.get("role", ""), "team": p.get("team", ""),
                  "email": p.get("email", ""), "open": [], "done": [], "shipped": [], "acs": 0, "commits": [],
                  "tokens": 0, "jira_open": [], "jira_done": [], "last": None, "flags": []}
              for h, p in team["people"].items() if p.get("active", True)}

    def touch(h, ts):
        if h in people and ts and (not people[h]["last"] or ts > people[h]["last"]):
            people[h]["last"] = ts

    reqs = {r.id: r for r in k.load_reqs()}
    log = k.read_log()
    last_event = {}
    for e in log:
        ts = parse_ts(e.get("ts"))
        if ts:
            last_event[e.get("req")] = max(ts, last_event.get(e.get("req"), ts))
        h = by_email(team, e.get("user"))
        touch(h, ts)
        if not ts or ts < cutoff or h not in people:
            continue
        ev = e.get("event")
        if ev == "ac_checked":
            people[h]["acs"] += 1
        elif ev == "shipped":
            people[h]["shipped"].append({"id": e.get("req"), "pr": e.get("pr")})

    unassigned, blocked, stale = [], [], []
    for r in reqs.values():
        h = resolve(k, team, r.meta.get("owner"), required=False, fuzzy=False)
        h = h if h in people else None
        item = {"id": r.id, "title": r.title, "status": r.status, "owner": h,
                "acs": f"{len(r.acs) - len(r.open_acs)}/{len(r.acs)}",
                "last": last_event.get(r.id).isoformat(timespec="minutes") if last_event.get(r.id) else None}
        if r.status in OPEN:
            (people[h]["open"] if h else unassigned).append(item)
            if r.status == "blocked":
                blocked.append(item)
            le = last_event.get(r.id)
            if r.status != "blocked" and le and (now - le).days >= cfg["stale_days"]:
                stale.append({**item, "idle_days": (now - le).days})
        elif r.status == "done" and h:
            done_on = parse_ts(r.meta.get("completed"))
            if done_on and done_on >= cutoff.replace(hour=0, minute=0, second=0):
                people[h]["done"].append(item)

    unknown = {}
    for c in git_commits(k, days, fetch):
        h = by_email(team, c["email"])
        if h in people:
            people[h]["commits"].append(c)
            touch(h, parse_ts(c["ts"]))
        elif not h:
            unknown[c["email"]] = unknown.get(c["email"], 0) + 1

    try:
        import usage
        for e in usage.load(k, since_days=days):
            h = by_email(team, e.get("user"))
            if h in people:
                people[h]["tokens"] += e.get("total_tokens", 0)
    except Exception:
        pass

    jira_note = None
    if use_jira and jira_ready(k):
        for h, p in people.items():
            jid = team["people"][h].get("jira_id")
            if not jid:
                continue
            try:
                p["jira_open"], p["jira_done"] = jira_issues_for(k, jid, days)
            except k.JiraError as e:
                jira_note = f"Jira not read: {e}"
                break
    elif use_jira:
        jira_note = "Jira not configured or JIRA_API_TOKEN not set; Jira columns are empty."

    local_keys = set(reqs)
    for h, p in people.items():
        p["jira_open"] = [i for i in p["jira_open"] if i["key"] not in local_keys]   # don't count a ticket twice
        load = len(p["open"]) + len(p["jira_open"])
        if load > cfg["max_open"]:
            p["flags"].append(f"overloaded: {load} open items (limit {cfg['max_open']})")
        if not load:
            p["flags"].append("has nothing assigned")
        if not p["last"] or p["last"] < cutoff:
            p["flags"].append(f"no activity in the last {days} days")
        if any(i["status"] == "blocked" for i in p["open"]):
            p["flags"].append("blocked: " + ", ".join(i["id"] for i in p["open"] if i["status"] == "blocked"))
        p["last"] = p["last"].isoformat(timespec="minutes") if p["last"] else None
        p["done_count"] = len(p["done"]) + len([i for i in p["jira_done"] if i["key"] not in local_keys])

    return {"generated": now.isoformat(timespec="minutes"), "days": days, "project": os.path.basename(k.ROOT),
            "people": people, "unassigned": unassigned, "blocked": blocked, "stale": stale,
            "unknown_authors": unknown, "jira_note": jira_note,
            "totals": {"done": sum(p["done_count"] for p in people.values()),
                       "shipped": sum(len(p["shipped"]) for p in people.values()),
                       "commits": sum(len(p["commits"]) for p in people.values()),
                       "open": sum(len(p["open"]) + len(p["jira_open"]) for p in people.values()) + len(unassigned),
                       "blocked": len(blocked)}}


# ----------------------------------------------------------------- report

def short(n):
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1e3 else str(n)


def attention(d):
    out = []
    for i in d["blocked"]:
        out.append(f"{i['id']} is blocked ({i['title']}), owner {i['owner'] or 'nobody'}")
    for i in d["stale"]:
        out.append(f"{i['id']} has had no activity for {i['idle_days']} days ({i['title']}), owner {i['owner'] or 'nobody'}")
    for i in d["unassigned"]:
        out.append(f"{i['id']} has no owner ({i['title']})")
    for p in d["people"].values():
        out += [f"{p['name']}: {f}" for f in p["flags"] if not f.startswith("blocked")]
    if d["unknown_authors"]:
        out.append("Commits from people not in the roster: " + ", ".join(f"{e} ({n})" for e, n in d["unknown_authors"].items()))
    return out


def render_text(d):
    t = d["totals"]
    lines = [f"# {d['project']}: team progress, last {d['days']} days", "",
             f"Done {t['done']} · PRs {t['shipped']} · Commits {t['commits']} · Open {t['open']} · Blocked {t['blocked']}", ""]
    att = attention(d)
    if att:
        lines += ["## Needs attention", ""] + [f"- {a}" for a in att] + [""]
    lines += ["## People", "", "| Person | Role | Done | PRs | ACs | Commits | Open | Tokens | Last active |",
              "|---|---|---|---|---|---|---|---|---|"]
    for p in sorted(d["people"].values(), key=lambda p: p["name"].lower()):
        lines.append(f"| {p['name']} | {p['role'] or '-'} | {p['done_count']} | {len(p['shipped'])} | {p['acs']} | "
                     f"{len(p['commits'])} | {len(p['open']) + len(p['jira_open'])} | {short(p['tokens'])} | "
                     f"{(p['last'] or 'never')[:10]} |")
    lines.append("")
    for p in sorted(d["people"].values(), key=lambda p: p["name"].lower()):
        lines.append(f"### {p['name']}")
        work = [f"{i['id']} {i['title']} ({i['status']}, ACs {i['acs']})" for i in p["open"]]
        work += [f"{i['key']} {i['summary']} ({i.get('status') or 'open'})" for i in p["jira_open"]]
        done = [f"{i['id']} {i['title']}" for i in p["done"]] + [f"{i['key']} {i['summary']}" for i in p["jira_done"]]
        lines.append("Working on: " + ("; ".join(work) if work else "nothing assigned"))
        if done:
            lines.append("Finished: " + "; ".join(done))
        if p["shipped"]:
            lines.append("PRs: " + "; ".join(f"{s['id']} {s['pr'] or ''}".strip() for s in p["shipped"]))
        lines.append("")
    if d["jira_note"]:
        lines += [f"_{d['jira_note']}_", ""]
    lines.append("_Counts come from git, Jira and the SDLC log. They show activity, not the value of the work: "
                 "read them alongside the items themselves._")
    return "\n".join(lines) + "\n"


def render_html(d):
    e = html.escape
    t = d["totals"]
    css = ("body{font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;color:#1f2328;max-width:820px;margin:0 auto;padding:16px}"
           "h1{font-size:20px}h2{font-size:16px;margin-top:24px}h3{font-size:14px;margin:16px 0 4px}"
           "table{border-collapse:collapse;width:100%;font-size:13px}th,td{border-bottom:1px solid #d0d7de;padding:6px;text-align:left}"
           "th{background:#f6f8fa}.k{display:inline-block;margin-right:16px}.k b{font-size:18px;display:block}"
           ".warn{color:#9a6700}.muted{color:#656d76;font-size:12px}li{margin:2px 0}")
    h = [f"<html><head><meta charset='utf-8'><style>{css}</style></head><body>",
         f"<h1>{e(d['project'])}: team progress, last {d['days']} days</h1><div>"]
    for label, key in (("Done", "done"), ("PRs", "shipped"), ("Commits", "commits"), ("Open", "open"), ("Blocked", "blocked")):
        h.append(f"<span class='k'><b>{t[key]}</b>{label}</span>")
    h.append("</div>")
    att = attention(d)
    if att:
        h.append("<h2>Needs attention</h2><ul>" + "".join(f"<li class='warn'>{e(a)}</li>" for a in att) + "</ul>")
    h.append("<h2>People</h2><table><tr><th>Person</th><th>Role</th><th>Done</th><th>PRs</th><th>ACs</th>"
             "<th>Commits</th><th>Open</th><th>Tokens</th><th>Last active</th></tr>")
    ppl = sorted(d["people"].values(), key=lambda p: p["name"].lower())
    for p in ppl:
        h.append(f"<tr><td>{e(p['name'])}</td><td>{e(p['role'] or '-')}</td><td>{p['done_count']}</td>"
                 f"<td>{len(p['shipped'])}</td><td>{p['acs']}</td><td>{len(p['commits'])}</td>"
                 f"<td>{len(p['open']) + len(p['jira_open'])}</td><td>{short(p['tokens'])}</td>"
                 f"<td>{e((p['last'] or 'never')[:10])}</td></tr>")
    h.append("</table>")
    for p in ppl:
        h.append(f"<h3>{e(p['name'])}</h3><ul>")
        work = [f"{i['id']} {i['title']} ({i['status']}, ACs {i['acs']})" for i in p["open"]]
        work += [f"{i['key']} {i['summary']} ({i.get('status') or 'open'})" for i in p["jira_open"]]
        done = [f"{i['id']} {i['title']}" for i in p["done"]] + [f"{i['key']} {i['summary']}" for i in p["jira_done"]]
        h.append(f"<li>Working on: {e('; '.join(work) if work else 'nothing assigned')}</li>")
        if done:
            h.append(f"<li>Finished: {e('; '.join(done))}</li>")
        for s in p["shipped"]:
            pr = e(s["pr"] or "")
            h.append(f"<li>PR for {e(s['id'] or '')}: <a href='{pr}'>{pr}</a></li>" if pr else f"<li>Shipped {e(s['id'] or '')}</li>")
        h.append("</ul>")
    if d["jira_note"]:
        h.append(f"<p class='muted'>{e(d['jira_note'])}</p>")
    h.append("<p class='muted'>Counts come from git, Jira and the SDLC log. They show activity, not the value of the "
             f"work: read them alongside the items themselves. Generated {e(d['generated'])} by the SDLC plugin.</p>")
    h.append("</body></html>")
    return "".join(h)


def save_report(k, d):
    init(k)
    out = os.path.join(pm_dir(k), "reports")
    os.makedirs(out, exist_ok=True)
    stem = os.path.join(out, f"{d['generated'][:10]}-team")
    with open(stem + ".md", "w") as f:
        f.write(render_text(d))
    with open(stem + ".html", "w") as f:
        f.write(render_html(d))
    return stem


# ------------------------------------------------------------------ email

def recipients(k, team, spec):
    out = []
    for s in spec or []:
        s = s.strip()
        if s.startswith("role:") or s.startswith("team:"):
            field, val = s.split(":", 1)
            out += [p.get("email") for p in team["people"].values()
                    if (p.get(field) or "").lower() == val.lower() and p.get("active", True)]
        elif "@" in s:
            out.append(s)
        else:
            h = resolve(k, team, s)
            out.append(team["people"][h].get("email"))
    if not spec:
        out = [p.get("email") for p in team["people"].values() if p.get("role") in ("manager", "lead") and p.get("active", True)]
    return sorted({x for x in out if x})


def send_email(k, to, subject, text, html_body):
    import smtplib
    import ssl
    from email.message import EmailMessage
    c = pm_cfg(k)
    host = os.environ.get("SMTP_HOST") or c["smtp_host"]
    port = int(os.environ.get("SMTP_PORT") or c["smtp_port"])
    user, pw = os.environ.get("SMTP_USER"), os.environ.get("SMTP_PASSWORD")
    sender = os.environ.get("SMTP_FROM") or c["smtp_from"] or user
    if not host or not sender:
        sys.exit("Email is not configured: set pm.smtp_host and pm.smtp_from in .pm/config.json (or SMTP_HOST / "
                 "SMTP_FROM), and SMTP_USER / SMTP_PASSWORD in the environment. Never put the password in the repo.")
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, sender, ", ".join(to)
    msg.set_content(text)
    msg.add_alternative(html_body, subtype="html")
    sec = c["smtp_security"]
    ctx = ssl.create_default_context()
    srv = smtplib.SMTP_SSL(host, port, context=ctx, timeout=30) if sec == "ssl" else smtplib.SMTP(host, port, timeout=30)
    try:
        if sec == "starttls":
            srv.starttls(context=ctx)
        if user and pw:
            srv.login(user, pw)
        srv.send_message(msg)
    finally:
        srv.quit()


# ------------------------------------------------------------ suggestions

def words(s):
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if len(w) > 2}   # "orders" ~ "order"


def suggest(k, ticket, d):
    """Rank people for a ticket: focus-area matches first, then the lightest current load."""
    team = load_team(k)
    text = words(ticket.get("summary")) | words(" ".join(ticket.get("labels") or [])) | words(ticket.get("type"))
    rows = []
    for h, p in d["people"].items():
        areas = [a for a in team["people"][h].get("areas") or [] if words(a) & text]
        load = len(p["open"]) + len(p["jira_open"])
        rows.append((len(areas) * 2 - load, h, areas, load))
    return sorted(rows, key=lambda r: (-r[0], r[3], r[1]))


# --------------------------------------------------------------- commands

def cmd_team(k, a):
    team = load_team(k)
    people = team["people"]
    if a.action == "list":
        if a.json:
            print(json.dumps(team, indent=2))
            return
        if not people:
            print(f"No team yet. Add people with `{TOOL} team add \"Name\" --email ... --role developer --team backend`.")
            return
        me = by_email(team, current_email(k))
        for h, p in sorted(people.items(), key=lambda x: ((x[1].get("team") or ""), x[0])):
            print(f"{'*' if h == me else ' '} {h:12} {p.get('name', ''):22} {p.get('role') or '-':10} "
                  f"{p.get('team') or '-':10} {p.get('email') or '-':28} jira:{'yes' if p.get('jira_id') else 'no ':3} "
                  f"gh:{p.get('github') or '-':12} "
                  f"{','.join(p.get('areas') or [])}{'' if p.get('active', True) else '  (inactive)'}")
        return
    if a.action == "whoami":
        h = by_email(team, current_email(k))
        print(f"{h}: {people[h].get('name')}" if h else f"{current_email(k) or 'no git user.email'} is not in the roster")
        return
    if not a.who:
        sys.exit(f"usage: {TOOL} team {a.action} NAME ...")
    if a.action == "add":
        h = a.handle or handle_for(a.who)
        if h in people:
            sys.exit(f"'{h}' is already in the team. Change it with `{TOOL} team set {h} ...` or pass --handle.")
        if a.email and by_email(team, a.email):
            sys.exit(f"{a.email} already belongs to '{by_email(team, a.email)}'.")
        people[h] = {"name": a.who, "email": (a.email or "").lower(), "role": a.role or "developer",
                     "team": a.team or "", "areas": split(a.areas), "git_emails": split(a.git_email, lower=True),
                     "jira_id": a.jira_id or "", "github": a.github or "", "slack_id": a.slack_id or "", "active": True}
        msg = f"Added {a.who} as '{h}'"
        if not a.jira_id and a.email and jira_ready(k) and not a.no_jira:
            try:
                hits = [u for u in jira_users(k, a.email) if (u["email"] or "").lower() == a.email.lower()] or jira_users(k, a.email)
                if len(hits) == 1:
                    people[h]["jira_id"] = hits[0]["id"]
                    msg += f", linked to Jira user {hits[0]['name']}"
                else:
                    msg += f" (Jira user not linked: {len(hits)} matches for {a.email}; use `team set {h} --jira-id ...`)"
            except k.JiraError as e:
                msg += f" (Jira user not linked: {e})"
        save_team(k, team)
        print(msg)
    else:
        h = resolve(k, team, a.who)
        if a.action == "remove":
            if a.delete:
                del people[h]
                print(f"Removed '{h}' from the team.")
            else:
                people[h]["active"] = False
                print(f"'{h}' is now inactive (kept for history; --delete removes them).")
        elif a.action == "set":
            p = people[h]
            for field in ("email", "role", "team", "jira_id", "github", "slack_id"):
                if getattr(a, field) is not None:
                    p[field] = getattr(a, field).lower() if field == "email" else getattr(a, field)
            if a.who_name:
                p["name"] = a.who_name
            if a.areas is not None:
                p["areas"] = split(a.areas)
            if a.git_email is not None:
                p["git_emails"] = sorted(set(p.get("git_emails") or []) | set(split(a.git_email, lower=True)))
            if a.active:
                p["active"] = True
            print(f"Updated '{h}': " + json.dumps(p))
        save_team(k, team)


def split(s, lower=False):
    out = [x.strip() for x in (s or "").split(",") if x.strip()]
    return [x.lower() for x in out] if lower else out


def cmd_pm(k, a):
    if a.action in ("status", "report", "email"):
        if not load_team(k)["people"]:
            sys.exit(f"No team yet. Add people first: `{TOOL} team add \"Name\" --email ... --role ... --team ...`.")
        days = a.days or pm_cfg(k)["report_days"]
        d = collect(k, days if a.action != "status" else 1, fetch=a.fetch, use_jira=not a.no_jira)
    if a.action == "status":
        if a.json:
            print(json.dumps(d, indent=2, default=str))
            return
        for p in sorted(d["people"].values(), key=lambda p: p["name"].lower()):
            work = [f"{i['id']} ({i['status']}, ACs {i['acs']})" for i in p["open"]]
            work += [f"{i['key']} (Jira)" for i in p["jira_open"]]
            print(f"{p['name']:22} {', '.join(work) or 'nothing assigned'}"
                  + (f"   last active {p['last'][:16]}" if p["last"] else ""))
        for i in d["unassigned"]:
            print(f"{'(no owner)':22} {i['id']} {i['title']} ({i['status']})")
        att = [x for x in attention(d) if "no activity in the last 1 days" not in x]
        if att:
            print("\nNeeds attention:\n  - " + "\n  - ".join(att))
    elif a.action == "report":
        if a.json:
            print(json.dumps(d, indent=2, default=str))
            return
        stem = save_report(k, d)
        print(render_text(d))
        print(f"Saved {k.rel(stem)}.md and .html")
    elif a.action == "email":
        team = load_team(k)
        to = recipients(k, team, a.to or pm_cfg(k)["report_to"])
        if not to:
            sys.exit("Nobody to send to: set pm.report_to in .pm/config.json, pass --to, or give someone the "
                     "manager or lead role.")
        stem = save_report(k, d)
        subject = f"[{d['project']}] Team progress, week to {d['generated'][:10]}"
        if a.dry_run:
            print(f"DRY RUN: would email {', '.join(to)}\nSubject: {subject}\nReport: {k.rel(stem)}.html")
            return
        send_email(k, to, subject, render_text(d), render_html(d))
        print(f"Sent \"{subject}\" to {', '.join(to)} (copy in {k.rel(stem)}.html)")
    elif a.action == "assign":
        assign(k, a)
    elif a.action == "next":
        what_next(k, a)
    elif a.action == "suggest":
        if not a.target:
            sys.exit(f"usage: {TOOL} suggest TICKET-KEY|REQ-ID")
        req = k.get_req(a.target)
        if req:
            ticket = {"summary": req.title, "labels": req.meta.get("labels") or [], "type": req.meta.get("type")}
        else:
            try:
                ticket = k.jira_issue(a.target)
            except k.JiraError as e:
                sys.exit(str(e))
        rows = suggest(k, ticket, collect(k, 7, use_jira=not a.no_jira))
        print(f"Who could take {a.target} ({ticket.get('summary', '')}):")
        for score, h, areas, load in rows[:5]:
            print(f"  {h:12} open items {load}" + (f", knows {', '.join(areas)}" if areas else ""))
    elif a.action == "schedule":
        schedule(k, a)


def cmd_jira(k, a):
    try:
        if a.action == "check":
            me = k.jira_request("GET", "myself")
            print(f"Jira OK: {k.jira_cfg()['base_url']} as {me.get('displayName') or me.get('name')}")
        elif a.action == "users":
            for u in jira_users(k, a.arg or ""):
                print(f"{u['id']:30} {u['name']:24} {u['email']}")
        elif a.action == "assign":
            if not a.arg:
                sys.exit(f"usage: {TOOL} jira assign KEY [PERSON]   (no person = unassign)")
            who = a.text
            jira_assign(k, a.arg, jira_id_of(k, who) if who else None)
            print(f"{a.arg} assigned to {who}" if who else f"{a.arg} unassigned")
        elif a.action == "create":
            if not a.arg:
                sys.exit(f'usage: {TOOL} jira create "SUMMARY" [--type Story] [--description TEXT|-] [--assignee PERSON] '
                         "[--label L] [--priority P] [--parent KEY]")
            desc = sys.stdin.read() if a.description == "-" else (a.description or "")
            key = jira_create(k, a.arg, a.type, desc, jira_id_of(k, a.assignee) if a.assignee else None,
                              a.label, a.priority, a.parent)
            print(f"Created {key}: {a.arg}" + (f" (assigned to {a.assignee})" if a.assignee else "")
                  + f"\n{k.jira_cfg()['base_url']}/browse/{key}")
    except k.JiraError as e:
        sys.exit(str(e))


def jira_id_of(k, who):
    team = load_team(k)
    h = resolve(k, team, who)
    return team["people"][h].get("jira_id") or sys.exit(
        f"{team['people'][h].get('name')} has no Jira id: `{TOOL} team set {h} --jira-id ...` "
        f"(find it with `{TOOL} jira users <email>`).")


def assign(k, a):
    """Give a requirement or Jira ticket an owner: `owner:` in the requirement, and the Jira assignee for Jira keys."""
    if not a.target or not a.who:
        sys.exit(f"usage: {TOOL} assign <REQ-ID|JIRA-KEY> <person>")
    team = load_team(k)
    h = resolve(k, team, a.who)
    p = team["people"][h]
    done = []
    req = k.get_req(a.target)
    if req:
        k.set_meta(req.path, "owner", h)
        k.log_event(req.id, {"event": "assigned", "owner": h})     # the SDLC change log, so its history shows it
        done.append(f"{req.relpath} owner: {h}")
    is_jira = re.fullmatch(r"[A-Z][A-Z0-9]+-\d+", a.target) and not a.target.startswith("REQ-")
    if is_jira and not a.no_jira:
        if not p.get("jira_id"):
            done.append(f"Jira not changed: {p.get('name')} has no Jira id (`{TOOL} team set {h} --jira-id ...`)")
        else:
            try:
                jira_assign(k, a.target, p["jira_id"])
                done.append(f"Jira {a.target} assigned to {p.get('name')}")
            except k.JiraError as e:
                sys.exit(f"Jira assign failed: {e}")
    if not done:
        sys.exit(f"{a.target} is neither a requirement here nor a Jira key.")
    print("\n".join(done))


def what_next(k, a):
    team = load_team(k)
    h = resolve(k, team, a.target or "me")
    p = team["people"][h]
    d = collect(k, 7, use_jira=not a.no_jira)
    me = d["people"].get(h) or {"open": [], "jira_open": []}
    import workflow as wf
    print(f"{p.get('name')}:")
    order = {"blocked": 0, "active": 1, "in-review": 2, "draft": 3}
    lines = []
    for i in sorted(me["open"], key=lambda i: order.get(i["status"], 9)):
        r = k.get_req(i["id"])
        flow = wf.suggest_workflow(r)
        hint = {"blocked": "waiting on a human: see the requirement's Jira comments or ask the approver",
                "in-review": "PR is in review: answer review comments",
                }.get(i["status"], f"/sdlc → resume, or `sdlc workflow start {flow} --ticket {i['id']} --from auto`")
        lines.append(f"  {i['id']} {i['title']} ({i['status']}, ACs {i['acs']}): {hint}")
    for i in me["jira_open"]:
        lines.append(f"  {i['key']} {i['summary']} (Jira, {i.get('status') or 'open'}): {'/sdlc:pick ' + i['key'] if os.path.isdir(k.SDLC) else 'open it in Jira'}")
    if lines:
        print("\n".join(lines))
        return
    print("  Nothing assigned.")
    if jira_ready(k) and not a.no_jira:
        try:
            jql = k.config()["jira"]["ready_jql"].replace("{project}", k.jira_cfg()["project_key"] or "EMPTY")
            ready = k.jira_search(jql, 10)
        except k.JiraError:
            ready = []
        areas = {w for x in p.get("areas") or [] for w in words(x)}
        ready.sort(key=lambda t: -len(areas & words(t["summary"])))
        if ready:
            print("  Ready tickets (best match first); ask your lead or run `pm assign KEY me`:")
            for t in ready[:5]:
                print(f"    {t['key']} {t['summary']}")


def schedule(k, a):
    """Weekly email from cron on one machine (the email runs `sdlc` directly; Claude isn't involved)."""
    days = {"mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6, "sun": 0}
    dow = days.get((a.day or "mon")[:3].lower())
    if dow is None:
        sys.exit("--day must be mon..sun")
    envf = os.path.expanduser("~/.config/pm/pm.env")
    core = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pm_cli.py")
    tag = f"# pm-weekly {k.ROOT}"
    line = (f"0 {a.hour} * * {dow} [ -f {envf} ] && . {envf}; cd {k.ROOT} && CLAUDE_PROJECT_DIR={k.ROOT} "
            f"python3 {core} email --fetch >> {os.path.join(pm_dir(k), 'reports', 'cron.log')} 2>&1 {tag}")
    print("Cron line for the weekly email:\n  " + line)
    print(f"\nCron doesn't read your shell profile. Put the secrets in {envf} (chmod 600), as `export` lines:\n"
          "  SMTP_USER, SMTP_PASSWORD (and SMTP_HOST/SMTP_FROM if not in config), JIRA_EMAIL, JIRA_API_TOKEN")
    if not a.install:
        print(f"\nRun `{TOOL} schedule --install` to add it to this machine's crontab "
              "(it replaces an earlier line for this project). The machine must be on at that time.")
        return
    cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    keep = [l for l in (cur.stdout if cur.returncode == 0 else "").splitlines() if not l.endswith(tag)]
    r = subprocess.run(["crontab", "-"], input="\n".join(keep + [line]) + "\n", text=True, capture_output=True)
    if r.returncode:
        sys.exit(f"crontab failed: {r.stderr.strip()}")
    os.makedirs(os.path.join(pm_dir(k), "reports"), exist_ok=True)
    print("Installed in this machine's crontab.")
