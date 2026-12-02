"""Daily updates: fetch each person's day from Jira, GitHub, git and their update message, verify what the message
claims against that evidence, and rank people on a score whose weights live in .pm/config.json. Standard library only.

    pm daily run [--date YYYY-MM-DD] [--email]    fetch, verify, score; saves .pm/daily/<date>.json, .md and .html
    pm daily show [--date ...]                    print a saved day again
    pm daily rank [--days 7]                      ranking over saved days
    pm daily post "what I did ..."                record an update in .pm/updates/ (the `local` message source)
    pm daily schedule [--install] [--hour 19]     weekday cron line

The day report for date D scores activity on D, and verifies the update messages posted on D against evidence from the
start of the previous workday to the end of D, so both morning stand-ups ("yesterday I ...") and end-of-day updates
check out.

Settings in .pm/config.json (all optional):
    "github":   {"repos": ["owner/name"], "api_url": "https://api.github.com"}   repos default: the git remotes
    "messages": {"source": "teams,email", "teams_team_id": ..., "teams_channel_id": ..., "imap_host": ..., ...}
    "daily":    {"weights": {...}, "caps": {...}, "done_statuses": [...], "workdays": [0, 1, 2, 3, 4]}
Secrets only from the environment: GITHUB_TOKEN, JIRA_EMAIL / JIRA_API_TOKEN, TEAMS_TENANT_ID / TEAMS_CLIENT_ID /
TEAMS_CLIENT_SECRET, IMAP_USER / IMAP_PASSWORD, SLACK_BOT_TOKEN.
People are matched through the roster: email and git_emails, jira_id, github (login) and slack_id; Teams and email
senders by their email address.
"""
import datetime as dt
import html
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

import pm

DEFAULT_DAILY = {
    "weights": {                     # points per item; activity is a signal for a conversation, not a measure of value
        "commits": 1, "prs_opened": 3, "prs_merged": 5, "reviews": 2, "jira_done": 5, "jira_moved": 1,
        "jira_comments": 0.5, "worklog_hours": 0.5, "update_posted": 2, "claims_verified": 1, "claims_unverified": -1,
    },
    "caps": {"commits": 10, "jira_comments": 10, "worklog_hours": 8, "reviews": 10},   # so volume can't be gamed
    "done_statuses": ["Done", "Closed", "Resolved"],
    "workdays": [0, 1, 2, 3, 4],     # Monday = 0
}
DEFAULT_GITHUB = {"repos": [], "api_url": "https://api.github.com"}
DEFAULT_MESSAGES = {
    "source": "",                    # teams | email | slack | local, or several: "teams,email"
    "teams_team_id": "", "teams_channel_id": "",                    # Teams: the updates channel
    "imap_host": "", "imap_port": 993, "imap_security": "ssl",      # email: ssl | starttls | none
    "mailbox": "INBOX", "subject": "",                               # subject: only mails containing this
    "channel": "",                                                   # Slack channel id
}
JIRA_KEY = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b")
PLAN = re.compile(r"^\s*(today|plan|planned|planning|next|tomorrow|will|going to|to do|todo)\b", re.I)
BLOCK = re.compile(r"^\s*(blocker|blockers|blocked|impediment|waiting on|stuck)\b", re.I)
DONE = re.compile(r"^\s*(yesterday|done|did|completed|finished|worked on|progress)\b", re.I)


class SourceError(Exception):
    pass


def settings(k):
    raw = k.read_json(pm.pm_config_path(k), {})
    d = {**DEFAULT_DAILY, **(raw.get("daily") or {})}
    d["weights"] = {**DEFAULT_DAILY["weights"], **((raw.get("daily") or {}).get("weights") or {})}
    d["caps"] = {**DEFAULT_DAILY["caps"], **((raw.get("daily") or {}).get("caps") or {})}
    return d, {**DEFAULT_GITHUB, **(raw.get("github") or {})}, {**DEFAULT_MESSAGES, **(raw.get("messages") or {})}


def ts(s):
    """ISO time (Jira's +0000 too) or a Unix time -> aware datetime."""
    if isinstance(s, (int, float)) or re.fullmatch(r"\d+(\.\d+)?", str(s or "")):
        return dt.datetime.fromtimestamp(float(s)).astimezone()
    s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", (s or "").replace("Z", "+00:00"))
    return pm.parse_ts(s)


def day_bounds(day):
    start = dt.datetime.combine(day, dt.time()).astimezone()
    return start, start + dt.timedelta(days=1)


def prev_workday(day, workdays):
    d = day - dt.timedelta(days=1)
    for _ in range(7):
        if d.weekday() in workdays:
            return d
        d -= dt.timedelta(days=1)
    return day - dt.timedelta(days=1)


def text_of(body):
    return body if isinstance(body, str) else pm_k.adf_to_md(body) if body else ""


pm_k = None     # the sdlc module, set by run(); adf_to_md lives there


# ------------------------------------------------------------------ people

class People:
    """Maps any id a source gives (email, Jira id, GitHub login, Slack id) to a roster handle; remembers the rest."""
    def __init__(self, team):
        self.team = team
        self.unknown = {}

    def find(self, source, ident, label=None, record=True):
        if not ident:
            return None
        i = str(ident).lower()
        for h, p in self.team["people"].items():
            if ((source == "email" and i in pm.emails_of(p)) or (source == "jira" and i == (p.get("jira_id") or "").lower())
                    or (source == "github" and i == (p.get("github") or "").lower())
                    or (source == "slack" and i == (p.get("slack_id") or "").lower())):
                return h
        if record and (source != "email" or not i.endswith("noreply.github.com")):
            self.unknown.setdefault(f"{source}:{ident}", label or str(ident))
        return None


# ------------------------------------------------------------------ Jira

def jira_events(k, people, start, end, cfg):
    """Status moves, comments, work logged and issues created, by whoever did them (not only the assignee)."""
    proj = k.jira_cfg()["project_key"]
    scope = f"project = {proj} AND " if proj else ""
    keys = [i["key"] for i in k.jira_search(f'{scope}updated >= "{start:%Y-%m-%d %H:%M}" ORDER BY updated DESC', 100)]
    done = {s.lower() for s in cfg["done_statuses"]}
    out = []
    for key in keys:
        i = k.jira_request("GET", f"issue/{key}", query={"expand": "changelog",
                                                          "fields": "summary,status,comment,worklog,creator,created"})
        f = i.get("fields") or {}
        summary = f.get("summary", "")

        def add(kind, who, when, **extra):
            t = ts(when)
            if t and start <= t < end:
                u = who or {}
                out.append({"kind": kind, "who": people.find("jira", k.jira_user_id(u), u.get("displayName")),
                            "ts": t.isoformat(), "ref": key, "text": summary, "keys": [key], **extra})
        add("jira_created", f.get("creator"), f.get("created"))
        for h in (i.get("changelog") or {}).get("histories", []):
            for it in h.get("items", []):
                if it.get("field") == "status":
                    to = it.get("toString") or ""
                    add("jira_done" if to.lower() in done else "jira_moved", h.get("author"), h.get("created"),
                        detail=f"{it.get('fromString')} → {to}")
        for c in (f.get("comment") or {}).get("comments", []):
            add("jira_comment", c.get("author"), c.get("created"), detail=text_of(c.get("body"))[:200])
        for w in (f.get("worklog") or {}).get("worklogs", []):
            add("worklog", w.get("author"), w.get("started"), hours=round((w.get("timeSpentSeconds") or 0) / 3600, 2))
    return out


# ------------------------------------------------------------------ GitHub

def gh(gcfg, path, query=None):
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        raise SourceError("GITHUB_TOKEN is not set in the environment (a fine-grained token with read access to the "
                          "repos' contents and pull requests).")
    url = f"{(os.environ.get('GITHUB_API_URL') or gcfg['api_url']).rstrip('/')}/{path.lstrip('/')}"
    if query:
        url += "?" + urllib.parse.urlencode(query)
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                               "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "pm-plugin"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raise SourceError(f"GitHub {e.code} on {path}: {e.read()[:200].decode(errors='replace')}")
    except urllib.error.URLError as e:
        raise SourceError(f"GitHub unreachable: {e.reason}")


def github_repos(k, gcfg):
    if gcfg["repos"]:
        return gcfg["repos"]
    out = []
    for d in pm.repo_dirs(k):
        m = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(\.git)?$", k.sh("git", "remote", "get-url", "origin", cwd=d))
        if m:
            out.append(m.group(1))
    return out


def github_events(k, people, start, end, gcfg):
    out = []
    iso = lambda t: t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")   # noqa: E731
    for repo in github_repos(k, gcfg):
        for page in range(1, 6):
            rows = gh(gcfg, f"repos/{repo}/commits", {"since": iso(start), "until": iso(end), "per_page": 100, "page": page})
            for c in rows:
                login = (c.get("author") or {}).get("login")
                email = ((c.get("commit") or {}).get("author") or {}).get("email", "")
                who = people.find("github", login) if login else None
                who = who or people.find("email", email, record=not login)
                msg = ((c.get("commit") or {}).get("message") or "").split("\n")[0]
                out.append({"kind": "commit", "who": who, "ts": ((c.get("commit") or {}).get("author") or {}).get("date"),
                            "ref": c.get("sha", "")[:9], "text": msg, "repo": repo, "keys": JIRA_KEY.findall(msg)})
            if len(rows) < 100:
                break
        for page in range(1, 4):
            pulls = gh(gcfg, f"repos/{repo}/pulls", {"state": "all", "sort": "updated", "direction": "desc",
                                                      "per_page": 50, "page": page})
            for p in pulls:
                if (ts(p.get("updated_at")) or start) < start:
                    continue
                ref = f"{repo}#{p['number']}"
                keys = JIRA_KEY.findall(f"{p.get('title', '')} {(p.get('head') or {}).get('ref', '')}")
                base = {"ref": ref, "text": p.get("title", ""), "repo": repo, "number": p["number"], "keys": keys}
                author = (p.get("user") or {}).get("login")
                for kind, when in (("pr_opened", p.get("created_at")), ("pr_merged", p.get("merged_at"))):
                    t = ts(when) if when else None
                    if t and start <= t < end:
                        out.append({**base, "kind": kind, "who": people.find("github", author), "ts": when})
                for r in gh(gcfg, f"repos/{repo}/pulls/{p['number']}/reviews", {"per_page": 100}):
                    login = (r.get("user") or {}).get("login")
                    t = ts(r.get("submitted_at"))
                    if login and login != author and t and start <= t < end:
                        out.append({**base, "kind": "review", "who": people.find("github", login),
                                    "ts": r.get("submitted_at"), "detail": r.get("state", "")})
            if len(pulls) < 50 or (ts(pulls[-1].get("updated_at")) or start) < start:
                break
    return out


def git_events(k, people, start, end):
    """Commits on every local branch (pushed or not), so work outside the default branch counts too."""
    out = []
    for d in pm.repo_dirs(k):
        raw = k.sh("git", "log", "--all", "--no-merges", f"--since={start.isoformat()}", f"--until={end.isoformat()}",
                   "--format=%H%x1f%ae%x1f%aI%x1f%s", cwd=d, strip=False)
        for line in raw.splitlines():
            parts = line.split("\x1f")
            if len(parts) == 4:
                out.append({"kind": "commit", "who": people.find("email", parts[1]), "ts": parts[2], "ref": parts[0][:9],
                            "text": parts[3], "repo": os.path.basename(d), "keys": JIRA_KEY.findall(parts[3])})
    return out


# ---------------------------------------------------------------- messages

def slack(method, query):
    token = os.environ.get("SLACK_BOT_TOKEN")
    if not token:
        raise SourceError("SLACK_BOT_TOKEN is not set (a bot with channels:history, users:read and users:read.email, "
                          "invited to the updates channel).")
    url = f"{(os.environ.get('SLACK_API_URL') or 'https://slack.com/api').rstrip('/')}/{method}?{urllib.parse.urlencode(query)}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.loads(r.read())
    except urllib.error.URLError as e:
        raise SourceError(f"Slack unreachable: {e}")
    if not d.get("ok"):
        raise SourceError(f"Slack {method}: {d.get('error')}")
    return d


def slack_messages(people, start, end, mcfg):
    if not mcfg.get("channel"):
        raise SourceError("Set messages.channel in .pm/config.json to the updates channel's id (e.g. C0123456).")
    msgs, cursor, emails = [], None, {}
    while True:
        q = {"channel": mcfg["channel"], "oldest": f"{start.timestamp():.6f}", "latest": f"{end.timestamp():.6f}",
             "limit": 200, "inclusive": "true"}
        if cursor:
            q["cursor"] = cursor
        d = slack("conversations.history", q)
        for m in d.get("messages", []):
            if m.get("subtype") or not m.get("user") or not (m.get("text") or "").strip():
                continue
            u = m["user"]
            who = people.find("slack", u, record=False)
            if not who:
                if u not in emails:
                    try:
                        prof = slack("users.info", {"user": u}).get("user") or {}
                        emails[u] = ((prof.get("profile") or {}).get("email"), prof.get("real_name") or prof.get("name"))
                    except SourceError:
                        emails[u] = (None, None)
                who = people.find("email", emails[u][0], record=False) if emails[u][0] else None
                if not who:
                    people.unknown.setdefault(f"slack:{u}", emails[u][1] or emails[u][0] or u)
            msgs.append({"who": who, "ts": ts(m["ts"]).isoformat(), "text": m["text"], "source": "slack"})
        cursor = (d.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            return msgs


def http_json(url, headers=None, data=None):
    req = urllib.request.Request(url, headers=headers or {}, data=urllib.parse.urlencode(data).encode() if data else None)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raise SourceError(f"{e.code} from {url.split('?')[0]}: {e.read()[:300].decode(errors='replace')}")
    except urllib.error.URLError as e:
        raise SourceError(f"{url.split('?')[0]} unreachable: {e.reason}")


def html_text(s):
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", s or "")
    s = re.sub(r"(?i)<li[^>]*>", "- ", s)
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def teams_messages(people, start, end, mcfg):
    """Top-level posts and replies in one Teams channel, through Microsoft Graph with an app registration
    (application permissions ChannelMessage.Read.All and User.Read.All, granted by a Microsoft 365 admin)."""
    tenant, cid, secret = (os.environ.get(x) for x in ("TEAMS_TENANT_ID", "TEAMS_CLIENT_ID", "TEAMS_CLIENT_SECRET"))
    if not (tenant and cid and secret):
        raise SourceError("TEAMS_TENANT_ID, TEAMS_CLIENT_ID and TEAMS_CLIENT_SECRET are not all set (an Azure app "
                          "registration with ChannelMessage.Read.All and User.Read.All, admin-consented).")
    if not (mcfg.get("teams_team_id") and mcfg.get("teams_channel_id")):
        raise SourceError("Set messages.teams_team_id and messages.teams_channel_id in .pm/config.json (from the "
                          "channel's 'Get link to channel': groupId= and the 19:...@thread.tacv2 id).")
    login = (os.environ.get("MS_LOGIN_URL") or "https://login.microsoftonline.com").rstrip("/")
    graph = (os.environ.get("MS_GRAPH_URL") or "https://graph.microsoft.com/v1.0").rstrip("/")
    tok = http_json(f"{login}/{tenant}/oauth2/v2.0/token", data={
        "client_id": cid, "client_secret": secret, "grant_type": "client_credentials",
        "scope": "https://graph.microsoft.com/.default"})["access_token"]
    hdr = {"Authorization": f"Bearer {tok}"}
    base = (f"{graph}/teams/{urllib.parse.quote(mcfg['teams_team_id'])}/channels/"
            f"{urllib.parse.quote(mcfg['teams_channel_id'])}/messages")
    posts, url = [], f"{base}?$top=50&$expand=replies"
    for _ in range(20):                                   # newest first; stop once a page is older than the window
        d = http_json(url, hdr)
        page = d.get("value") or []
        for m in page:
            posts.append(m)
            posts += m.get("replies") or []
        url = d.get("@odata.nextLink")
        if not url or not page or all((ts(m.get("lastModifiedDateTime") or m.get("createdDateTime")) or end) < start
                                      for m in page):
            break
    msgs, emails = [], {}
    for m in posts:
        t = ts(m.get("createdDateTime"))
        u = ((m.get("from") or {}).get("user") or {})
        if m.get("messageType", "message") != "message" or m.get("deletedDateTime") or not t or not (start <= t < end) \
                or not u.get("id"):
            continue
        if u["id"] not in emails:
            try:
                info = http_json(f"{graph}/users/{urllib.parse.quote(u['id'])}?$select=mail,userPrincipalName", hdr)
                emails[u["id"]] = info.get("mail") or info.get("userPrincipalName")
            except SourceError:
                emails[u["id"]] = None
        who = people.find("email", emails[u["id"]], record=False) if emails[u["id"]] else None
        if not who:
            people.unknown.setdefault(f"teams:{emails[u['id']] or u['id']}", u.get("displayName") or u["id"])
        body = m.get("body") or {}
        text = html_text(body.get("content")) if body.get("contentType") == "html" else body.get("content", "")
        if text.strip():
            msgs.append({"who": who, "ts": t.isoformat(), "text": text, "source": "teams"})
    return msgs


def mail_body(msg):
    part = msg.get_body(preferencelist=("plain", "html"))
    text = part.get_content() if part else ""
    if part and part.get_content_type() == "text/html":
        text = html_text(text)
    keep = []
    for line in text.splitlines():
        if line.strip() in ("--", "-- ") or re.match(r"^On .+ wrote:$", line.strip()) or line.startswith("-----Original"):
            break                                                  # signature or the quoted thread below
        if not line.startswith(">"):
            keep.append(line)
    return "\n".join(keep).strip()


def email_messages(people, start, end, mcfg):
    """Daily-update emails from one mailbox over IMAP (read-only; nothing is marked read or moved)."""
    import email
    import email.policy
    import email.utils
    import imaplib
    import ssl
    host = os.environ.get("IMAP_HOST") or mcfg.get("imap_host")
    user, pw = os.environ.get("IMAP_USER"), os.environ.get("IMAP_PASSWORD")
    if not (host and user and pw):
        raise SourceError("Email updates need messages.imap_host in .pm/config.json (or IMAP_HOST) and IMAP_USER / "
                          "IMAP_PASSWORD in the environment (an app password, not the account password).")
    port, sec = int(os.environ.get("IMAP_PORT") or mcfg.get("imap_port") or 993), mcfg.get("imap_security", "ssl")
    try:
        c = imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context()) if sec == "ssl" else imaplib.IMAP4(host, port)
        if sec == "starttls":
            c.starttls(ssl.create_default_context())
        c.login(user, pw)
        c.select(mcfg.get("mailbox") or "INBOX", readonly=True)
        crit = ["SINCE", (start - dt.timedelta(days=1)).strftime("%d-%b-%Y"), "BEFORE", (end + dt.timedelta(days=1)).strftime("%d-%b-%Y")]
        if mcfg.get("subject"):
            crit += ["SUBJECT", '"' + mcfg["subject"].replace('"', "") + '"']
        _, ids = c.search(None, *crit)
        msgs = []
        for i in (ids[0] or b"").split()[-500:]:
            _, data = c.fetch(i, "(BODY.PEEK[])")
            raw = next((x[1] for x in data if isinstance(x, tuple)), None)
            if not raw:
                continue
            m = email.message_from_bytes(raw, policy=email.policy.default)
            try:
                t = email.utils.parsedate_to_datetime(m["Date"]).astimezone()
            except (TypeError, ValueError):
                continue
            if not (start <= t < end):
                continue
            name, addr = email.utils.parseaddr(m["From"] or "")
            who = people.find("email", addr, record=False)
            if not who:
                people.unknown.setdefault(f"email:{addr}", name or addr)
            text = mail_body(m)
            if text:
                msgs.append({"who": who, "ts": t.isoformat(), "text": text, "source": "email",
                             "subject": str(m["Subject"] or "")})
        c.logout()
        return msgs
    except (imaplib.IMAP4.error, OSError) as e:
        raise SourceError(f"IMAP {host}: {e}")


def updates_path(k, day):
    return os.path.join(pm.pm_dir(k), "updates", f"{day:%Y-%m-%d}.jsonl")


def local_messages(k, day):
    out = []
    p = updates_path(k, day)
    if os.path.exists(p):
        with open(p) as f:
            for line in f:
                try:
                    out.append({**json.loads(line), "source": "local"})
                except ValueError:
                    pass
    return out


# ------------------------------------------------------------- verification

def parse_update(text):
    """An update message -> claims: [{"text", "kind": done|plan|blocker, "keys", "prs", "shas"}]."""
    claims, section = [], "done"
    for raw in (text or "").splitlines():
        line = re.sub(r"<[^>|]+\|([^>]+)>", r"\1", raw)                   # Slack links <url|label> -> label
        line = re.sub(r"^[\s>*•·\-–\d.)]+", "", line).strip()
        if not line:
            continue
        head = re.match(r"^([A-Za-z ]{2,24}):\s*(.*)$", line.replace("*", ""))
        label, rest = (head.group(1), head.group(2)) if head else ("", line)
        for rx, kind in ((PLAN, "plan"), (BLOCK, "blocker"), (DONE, "done")):
            if rx.match(label or line):
                section = kind
                break
        body = rest if head else line
        if head and not rest.strip():
            continue
        if re.fullmatch(r"(none|nothing|n/?a|no blockers?)\.?", body.strip(), re.I):
            continue
        claims.append({"text": body, "kind": section, "keys": sorted(set(JIRA_KEY.findall(body))),
                       "prs": sorted(set(re.findall(r"(?:#|pull/|PR\s*)(\d+)\b", body, re.I))),
                       "shas": sorted(set(re.findall(r"\b[0-9a-f]{7,40}\b", body)))})
    return claims


def verify(claim, evidence):
    """'verified' (a ticket, PR or commit it names has activity), 'likely' (its words match activity), else 'unverified'."""
    hits = [e for e in evidence if set(claim["keys"]) & set(e.get("keys") or [])
            or (claim["prs"] and str(e.get("number")) in claim["prs"])
            or any(e.get("ref", "").startswith(s[:9]) for s in claim["shas"])]
    if hits:
        return "verified", hits
    if claim["keys"] or claim["prs"] or claim["shas"]:
        return "unverified", []
    w = pm.words(claim["text"])
    best = max(evidence, key=lambda e: len(w & pm.words(e.get("text"))), default=None)
    n = len(w & pm.words(best.get("text"))) if best else 0
    return ("likely", [best]) if w and (n >= 2 or n / len(w) >= 0.5) else ("unverified", [])


def analyse_person(msgs, evidence, today_events):
    text = "\n".join(m["text"] for m in msgs)
    claims = parse_update(text)
    used = set()
    for c in claims:
        if c["kind"] == "done":
            c["status"], hits = verify(c, evidence)
            c["evidence"] = list(dict.fromkeys(h["ref"] for h in hits))
            used |= {id(h) for h in hits}
    done = [c for c in claims if c["kind"] == "done"]
    ok = sum(c["status"] in ("verified", "likely") for c in done)
    verdict = ("no update" if not msgs else "nothing claimed" if not done else
               "verified" if ok == len(done) else "partial" if ok else "unverified")
    mentioned = {key for c in claims for key in c["keys"]} | {p for c in claims for p in c["prs"]}
    words = pm.words(text)
    unmentioned = [e for e in today_events if e["kind"] in ("pr_opened", "pr_merged", "review", "jira_done")
                   and id(e) not in used and not (set(e.get("keys") or []) & mentioned)
                   and str(e.get("number")) not in mentioned and len(words & pm.words(e.get("text"))) < 2]
    commits = [e for e in today_events if e["kind"] == "commit"]
    if commits and not any(id(e) in used or set(e["keys"]) & mentioned for e in commits) and msgs:
        unmentioned.append({"kind": "commits", "ref": f"{len(commits)} commit(s)", "text": commits[0]["text"]})
    return {"message": text, "claims": claims, "verdict": verdict,
            "unmentioned": [{"kind": e["kind"], "ref": e["ref"], "text": e.get("text", "")} for e in unmentioned]}


def score(counts, analysis, cfg):
    w, caps = cfg["weights"], cfg["caps"]
    parts = {}
    for key, n in counts.items():
        n = min(n, caps[key]) if key in caps else n
        if w.get(key) and n:
            parts[key] = round(w[key] * n, 2)
    done = [c for c in analysis["claims"] if c.get("kind") == "done"]
    if analysis["verdict"] != "no update":
        parts["update_posted"] = w["update_posted"]
    v = sum(c.get("status") in ("verified", "likely") for c in done)
    if v:
        parts["claims_verified"] = round(w["claims_verified"] * v, 2)
    if len(done) - v:
        parts["claims_unverified"] = round(w["claims_unverified"] * (len(done) - v), 2)
    return round(sum(parts.values()), 2), parts


# --------------------------------------------------------------- the day

def collect_day(k, day, use_jira=True, use_github=True, use_messages=True, fetch=False):
    global pm_k
    pm_k = k
    cfg, gcfg, mcfg = settings(k)
    team = pm.load_team(k)
    people = People(team)
    start, end = day_bounds(day)
    wstart, _ = day_bounds(prev_workday(day, cfg["workdays"]))
    events, errors = [], {}
    if fetch:
        for d in pm.repo_dirs(k):
            k.sh("git", "fetch", "-q", "--all", "--prune", cwd=d)
    events += git_events(k, people, wstart, end)
    if use_github and github_repos(k, gcfg) and (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")):
        try:
            events += github_events(k, people, wstart, end, gcfg)
        except SourceError as e:
            errors["github"] = str(e)
    elif use_github:
        errors["github"] = ("skipped: no GITHUB_TOKEN" if github_repos(k, gcfg)
                            else "skipped: no GitHub repos (github.repos in .pm/config.json, or a github.com remote)")
    if use_jira and pm.jira_ready(k):
        try:
            events += jira_events(k, people, wstart, end, cfg)
        except k.JiraError as e:
            errors["jira"] = str(e)
    elif use_jira:
        errors["jira"] = "skipped: Jira not configured or JIRA_API_TOKEN not set"
    msgs = []
    if use_messages:
        readers = {"teams": lambda: teams_messages(people, start, end, mcfg),
                   "email": lambda: email_messages(people, start, end, mcfg),
                   "slack": lambda: slack_messages(people, start, end, mcfg)}
        msgs = local_messages(k, day)                       # `pm daily post` always counts
        for src in [x.strip() for x in (mcfg["source"] or "").split(",") if x.strip() and x.strip() != "local"]:
            try:
                if src not in readers:
                    raise SourceError(f"unknown messages.source '{src}' (teams, email, slack or local)")
                msgs += readers[src]()
            except SourceError as e:
                errors[f"messages ({src})"] = str(e)
    # the same commit can come from git and GitHub: keep one
    seen, uniq = set(), []
    for e in events:
        key = (e["kind"], e["ref"][:9] if e["kind"] == "commit" else e["ref"], e.get("who"), e.get("detail"))
        if key not in seen:
            seen.add(key)
            uniq.append(e)
    rows = []
    for h, p in team["people"].items():
        if not p.get("active", True):
            continue
        mine = [e for e in uniq if e.get("who") == h]
        today = [e for e in mine if (ts(e["ts"]) or start) >= start]
        counts = {"commits": sum(e["kind"] == "commit" for e in today),
                  "prs_opened": sum(e["kind"] == "pr_opened" for e in today),
                  "prs_merged": sum(e["kind"] == "pr_merged" for e in today),
                  "reviews": sum(e["kind"] == "review" for e in today),
                  "jira_done": sum(e["kind"] == "jira_done" for e in today),
                  "jira_moved": sum(e["kind"] == "jira_moved" for e in today),
                  "jira_comments": sum(e["kind"] == "jira_comment" for e in today),
                  "worklog_hours": round(sum(e.get("hours", 0) for e in today if e["kind"] == "worklog"), 2)}
        a = analyse_person([m for m in msgs if m.get("who") == h], mine, today)
        total, parts = score(counts, a, cfg)
        rows.append({"handle": h, "name": p.get("name", h), "team": p.get("team", ""), "role": p.get("role", ""),
                     "score": total, "breakdown": parts, "counts": counts, **a,
                     "activity": sorted(today, key=lambda e: e["ts"])})
    rows.sort(key=lambda r: (-r["score"], r["name"].lower()))
    for n, r in enumerate(rows, 1):
        r["rank"] = n
    return {"project": os.path.basename(k.ROOT), "date": f"{day:%Y-%m-%d}", "generated": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "evidence_from": wstart.isoformat(), "people": rows, "unknown": people.unknown, "errors": errors,
            "unattributed_messages": [m for m in msgs if not m.get("who")], "weights": cfg["weights"]}


MARK = {"verified": "✓", "likely": "~", "unverified": "✗"}


def render_text(d):
    out = [f"Daily update for {d['project']}, {d['date']}", ""]
    for r in d["people"]:
        out.append(f"{r['rank']}. {r['name']}  score {r['score']}  update: {r['verdict']}")
        c = r["counts"]
        out.append(f"   commits {c['commits']}, PRs opened {c['prs_opened']}, merged {c['prs_merged']}, reviews {c['reviews']}, "
                   f"Jira done {c['jira_done']}, moved {c['jira_moved']}, comments {c['jira_comments']}, logged {c['worklog_hours']}h")
        for cl in r["claims"]:
            mark = MARK.get(cl.get("status"), {"plan": "→", "blocker": "!"}.get(cl["kind"], " "))
            ev = f"  [{', '.join(cl['evidence'][:3])}]" if cl.get("evidence") else ""
            out.append(f"   {mark} {cl['text'][:110]}{ev}")
        for u in r["unmentioned"]:
            out.append(f"   + not in the update: {u['ref']} {u['text'][:80]}")
        out.append("   score: " + (", ".join(f"{k} {v:+g}" for k, v in r["breakdown"].items()) or "0"))
        out.append("")
    if d["unknown"]:
        out.append("Activity from people not in the roster (add them, or set github / jira_id / slack_id): "
                   + ", ".join(f"{k} ({v})" for k, v in sorted(d["unknown"].items())))
    for src, e in d["errors"].items():
        out.append(f"{src}: {e}")
    out.append("✓ verified by a ticket, PR or commit it names   ~ words match that day's activity   ✗ no evidence found   "
               "→ plan   ! blocker")
    out.append("Scores count activity, not value. Use them to start a conversation, not to judge one.")
    return "\n".join(out)


def render_html(d):
    e = html.escape
    rows = []
    for r in d["people"]:
        claims = "".join(f"<li>{e(MARK.get(c.get('status'), {'plan': '→', 'blocker': '!'}.get(c['kind'], '')))} {e(c['text'])}"
                         + (f" <small>[{e(', '.join(c['evidence'][:3]))}]</small>" if c.get("evidence") else "") + "</li>"
                         for c in r["claims"])
        extra = "".join(f"<li>+ not in the update: {e(u['ref'])} {e(u['text'][:80])}</li>" for u in r["unmentioned"])
        parts = ", ".join(f"{e(k)} {v:+g}" for k, v in r["breakdown"].items()) or "0"
        rows.append(f"<tr><td>{r['rank']}</td><td><b>{e(r['name'])}</b><br><small>{e(r['team'])}</small></td>"
                    f"<td>{r['score']}<br><small>{parts}</small></td><td>{e(r['verdict'])}</td>"
                    f"<td><ul>{claims}{extra}</ul></td></tr>")
    notes = ""
    if d["unknown"]:
        notes += "<p>Activity from people not in the roster: " + e(", ".join(f"{k} ({v})" for k, v in sorted(d["unknown"].items()))) + "</p>"
    notes += "".join(f"<p>{e(s)}: {e(x)}</p>" for s, x in d["errors"].items())
    return (f"<html><body style='font-family:sans-serif'><h2>Daily update: {e(d['project'])}, {e(d['date'])}</h2>"
            "<table border=1 cellpadding=6 style='border-collapse:collapse'><tr><th>#</th><th>Person</th><th>Score</th>"
            f"<th>Update</th><th>Claims and evidence</th></tr>{''.join(rows)}</table>{notes}"
            "<p><small>✓ verified by a ticket, PR or commit it names · ~ words match that day's activity · ✗ no evidence "
            "found · → plan · ! blocker. Scores count activity, not value: use them to start a conversation, not to "
            "judge one.</small></p></body></html>")


def daily_dir(k):
    return os.path.join(pm.pm_dir(k), "daily")


def save(k, d):
    stem = os.path.join(daily_dir(k), d["date"])
    k.write_json(stem + ".json", d)
    with open(stem + ".md", "w") as f:
        f.write("```\n" + render_text(d) + "\n```\n")
    with open(stem + ".html", "w") as f:
        f.write(render_html(d))
    return stem


def rank(k, days, end_day):
    """Sum saved daily scores over the last `days` days (only days that were run)."""
    tot = {}
    have = []
    for i in range(days):
        day = end_day - dt.timedelta(days=i)
        d = k.read_json(os.path.join(daily_dir(k), f"{day:%Y-%m-%d}.json"), None)
        if not d:
            continue
        have.append(d["date"])
        for r in d["people"]:
            t = tot.setdefault(r["handle"], {"handle": r["handle"], "name": r["name"], "score": 0, "days": 0,
                                             "updates": 0, "verified": 0, "claims": 0, "counts": {}})
            t["score"] = round(t["score"] + r["score"], 2)
            t["days"] += 1
            t["updates"] += r["verdict"] != "no update"
            done = [c for c in r["claims"] if c["kind"] == "done"]
            t["claims"] += len(done)
            t["verified"] += sum(c.get("status") in ("verified", "likely") for c in done)
            for key, n in r["counts"].items():
                t["counts"][key] = round(t["counts"].get(key, 0) + n, 2)
    rows = sorted(tot.values(), key=lambda t: (-t["score"], t["name"].lower()))
    return sorted(have), rows


# ---------------------------------------------------------------- commands

def parse_day(s):
    if not s or s == "today":
        return dt.date.today()
    if s == "yesterday":
        return dt.date.today() - dt.timedelta(days=1)
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        sys.exit(f"--date must be YYYY-MM-DD, today or yesterday (got {s})")


def cmd(k, a):
    global pm_k
    pm_k = k
    day = parse_day(a.date)
    if a.action == "post":
        team = pm.load_team(k)
        h = pm.resolve(k, team, getattr(a, "as_who", None) or "me")
        text = sys.stdin.read() if a.text in (None, "-") else a.text
        if not text.strip():
            sys.exit('usage: pm daily post "Yesterday: ... Today: ... Blockers: ..."   (or - to read stdin)')
        p = updates_path(k, day)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a") as f:
            f.write(json.dumps({"who": h, "ts": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                                "text": text.strip()}) + "\n")
        print(f"Recorded {team['people'][h].get('name')}'s update for {day}.")
        return
    if a.action == "schedule":
        return schedule(k, a)
    if a.action == "rank":
        have, rows = rank(k, a.days or 7, day)
        if a.json:
            print(json.dumps({"days": have, "people": rows}, indent=2))
            return
        if not have:
            sys.exit(f"No saved days in the last {a.days or 7} days. Run `pm daily run` first (or schedule it).")
        print(f"Ranking over {len(have)} day(s) with data: {have[0]} to {have[-1]}")
        for n, t in enumerate(rows, 1):
            c = t["counts"]
            print(f"{n:2}. {t['name']:22} score {t['score']:7}  updates {t['updates']}/{t['days']}  "
                  f"claims verified {t['verified']}/{t['claims']}  commits {c.get('commits', 0)}  "
                  f"PRs merged {c.get('prs_merged', 0)}  reviews {c.get('reviews', 0)}  Jira done {c.get('jira_done', 0)}")
        print("Scores count activity, not value. Use them to start a conversation, not to judge one.")
        return
    if a.action == "show":
        d = k.read_json(os.path.join(daily_dir(k), f"{day:%Y-%m-%d}.json"), None)
        if not d:
            sys.exit(f"No saved day {day}. Run `pm daily run --date {day}`.")
    else:
        if not pm.load_team(k)["people"]:
            sys.exit("No team yet. Add people first: `pm team add \"Name\" --email ... --github LOGIN`.")
        d = collect_day(k, day, use_jira=not a.no_jira, use_github=not a.no_github, use_messages=not a.no_messages,
                        fetch=a.fetch)
        stem = save(k, d)
    if a.json:
        print(json.dumps(d, indent=2))
    else:
        print(render_text(d))
        if a.action == "run":
            print(f"Saved {k.rel(stem)}.json, .md and .html")
    if a.action == "run" and a.email:
        team = pm.load_team(k)
        to = pm.recipients(k, team, a.to or pm.pm_cfg(k)["report_to"])
        if not to:
            sys.exit("Nobody to send to: set pm.report_to, pass --to, or give someone the manager or lead role.")
        subject = f"[{d['project']}] Daily update {d['date']}"
        if a.dry_run:
            print(f"DRY RUN: would email {', '.join(to)}\nSubject: {subject}")
            return
        pm.send_email(k, to, subject, render_text(d), render_html(d))
        print(f"Sent \"{subject}\" to {', '.join(to)}")


def schedule(k, a):
    """Weekday cron line: the day's report in the evening, emailed to the managers."""
    cfg, _, _ = settings(k)
    dows = ",".join(str((w + 1) % 7) for w in sorted(cfg["workdays"]))      # cron: Sunday = 0
    envf = os.path.expanduser("~/.config/pm/pm.env")
    core = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pm_cli.py")
    tag = f"# pm-daily {k.ROOT}"
    hour = 19 if a.hour is None else a.hour
    line = (f"0 {hour} * * {dows} [ -f {envf} ] && . {envf}; cd {k.ROOT} && CLAUDE_PROJECT_DIR={k.ROOT} "
            f"python3 {core} daily run --fetch --email >> {os.path.join(daily_dir(k), 'cron.log')} 2>&1 {tag}")
    print("Cron line for the daily update:\n  " + line)
    print(f"\nPut the secrets in {envf} (chmod 600) as `export` lines: GITHUB_TOKEN, SLACK_BOT_TOKEN, JIRA_EMAIL, "
          "JIRA_API_TOKEN, SMTP_USER, SMTP_PASSWORD.")
    if not a.install:
        print("\nRun `pm daily schedule --install` to add it to this machine's crontab (it replaces an earlier line "
              "for this project).")
        return
    cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    keep = [l for l in (cur.stdout if cur.returncode == 0 else "").splitlines() if not l.endswith(tag)]
    r = subprocess.run(["crontab", "-"], input="\n".join(keep + [line]) + "\n", text=True, capture_output=True)
    if r.returncode:
        sys.exit(f"crontab failed: {r.stderr.strip()}")
    os.makedirs(daily_dir(k), exist_ok=True)
    print("Installed in this machine's crontab.")
