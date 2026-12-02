"""A small Jira stand-in for tests and the end-to-end run. Standard library only.

    python3 tests/mock_jira.py --port 8765 --issues tests/fixtures/jira_issues.json --state /tmp/jira-state.json

Serves the REST calls the kit makes, for API v2 (plain text) and v3 (Atlassian Document Format):
GET myself, GET issue/{key}, POST issue/{key}/comment, GET/POST issue/{key}/transitions, GET search and search/jql,
POST issue (create), PUT issue/{key}/assignee, GET issue/{key}?expand=changelog (from an issue's "history", with
"worklogs", "creator", "created" and comments' "author_id"/"created") and GET user/search (users from the issues file's "users" list when it
is an object {"issues": [...], "users": [...]}).
Any Authorization header is accepted. Comments, status changes, labels and assignees are written to --state so a test
can inspect what the kit did. In JQL, `labels = X`, `assignee = "id"`, `statusCategory = "To Do"`, `statusCategory = Done`
and `statusCategory != Done` are honoured; the rest is ignored.
"""
import argparse
import json
import re
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATUSES = ["To Do", "In Progress", "In Review", "Blocked", "Done"]


def to_adf(text):
    return {"type": "doc", "version": 1, "content": [
        {"type": "paragraph", "content": [{"type": "text", "text": p}] if p else []} for p in (text or "").split("\n")]}


def from_adf(node):
    if isinstance(node, str):
        return node
    if isinstance(node, dict):
        if node.get("type") == "text":
            return node.get("text", "")
        parts = [from_adf(c) for c in node.get("content", [])]
        return ("\n" if node.get("type") in ("doc", "bulletList", "orderedList") else "").join(parts)
    return ""


class Jira:
    def __init__(self, issues_path, state_path):
        with open(issues_path) as f:
            data = json.load(f)
        if isinstance(data, list):
            data = {"issues": data}
        self.issues = {i["key"]: i for i in data["issues"]}
        self.users = data.get("users") or [
            {"accountId": "acc-priya", "name": "priya", "displayName": "Priya Shah", "emailAddress": "priya@shop.test"},
            {"accountId": "acc-ravi", "name": "ravi", "displayName": "Ravi Kumar", "emailAddress": "ravi@shop.test"}]
        self.state_path = state_path
        self.lock = threading.Lock()
        for i in self.issues.values():
            i.setdefault("status", "To Do")
            i.setdefault("labels", [])
            i.setdefault("comments", [])
        self.save()

    def save(self):
        if self.state_path:
            with open(self.state_path, "w") as f:
                json.dump(list(self.issues.values()), f, indent=2)

    def issue_json(self, i, v, changelog=False):
        text = (lambda t: to_adf(t)) if v == "3" else (lambda t: t)
        user = lambda u: {"accountId": u, "name": u, "displayName": u} if u else None   # noqa: E731
        out = {"key": i["key"], "fields": {
            "summary": i["summary"], "description": text(i.get("description", "")),
            "status": {"name": i["status"], "statusCategory": {"name": "To Do" if i["status"] == "To Do" else "In Progress"}},
            "issuetype": {"name": i.get("type", "Story")}, "priority": {"name": i.get("priority", "Medium")},
            "labels": i["labels"], "attachment": [], "subtasks": [], "parent": None,
            "assignee": ({"accountId": i["assignee"], "name": i["assignee"]} if i.get("assignee") else None),
            "created": i.get("created"), "creator": user(i.get("creator")),
            "worklog": {"worklogs": [{"author": user(w["author"]), "started": w["started"],
                                      "timeSpentSeconds": w["seconds"]} for w in i.get("worklogs", [])]},
            "comment": {"comments": [{"author": {**(user(c.get("author_id")) or {}), "displayName": c["author"]},
                                      "created": c.get("created"), "body": text(c["body"])}
                                     for c in i["comments"]]}}}
        if changelog:   # fixture "history": [{"author", "created", "from", "to"}] = status changes
            out["changelog"] = {"histories": [{"author": user(h["author"]), "created": h["created"], "items": [
                {"field": "status", "fromString": h["from"], "toString": h["to"]}]} for h in i.get("history", [])]}
        return out


def make_handler(jira):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body=None):
            raw = json.dumps(body).encode() if body is not None else b""
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def route(self, method):
            u = urllib.parse.urlparse(self.path)
            m = re.match(r"^/rest/api/(2|3)/(.*)$", u.path)
            if not m:
                return self.send(404, {"errorMessages": ["not found"]})
            v, path = m.groups()
            q = urllib.parse.parse_qs(u.query)
            body = None
            if method in ("POST", "PUT"):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
            with jira.lock:
                if path == "myself":
                    return self.send(200, {"displayName": "Mock User", "name": "mock"})
                if path == "user/search":
                    term = ((q.get("query") or q.get("username") or [""])[0]).lower()
                    return self.send(200, [u for u in jira.users
                                           if term in (u["emailAddress"] + " " + u["displayName"] + " " + u["name"]).lower()])
                if path in ("search", "search/jql"):
                    jql = (q.get("jql") or [""])[0]
                    label = re.search(r"labels\s*=\s*([\w-]+)", jql)
                    who = re.search(r'assignee\s*=\s*"?([\w-]+)"?', jql)
                    cat = re.search(r'statusCategory\s*(!?=)\s*"?(To Do|Done)"?', jql)

                    def cat_ok(i):
                        if not cat:
                            return True
                        is_cat = (i["status"] == "Done") if cat.group(2) == "Done" else (i["status"] == "To Do")
                        return is_cat if cat.group(1) == "=" else not is_cat
                    hits = [i for i in jira.issues.values()
                            if (not label or label.group(1) in i["labels"])
                            and (not who or i.get("assignee") == who.group(1)) and cat_ok(i)]
                    return self.send(200, {"issues": [jira.issue_json(i, v) for i in hits]})
                if path == "issue" and method == "POST":
                    f = body["fields"]
                    proj = f["project"]["key"]
                    n = 1 + max([int(k.split("-")[1]) for k in jira.issues if k.startswith(proj + "-")] or [0])
                    a = f.get("assignee") or {}
                    i = {"key": f"{proj}-{n}", "summary": f["summary"], "type": f["issuetype"]["name"],
                         "description": from_adf(f.get("description")) if v == "3" else f.get("description", ""),
                         "labels": f.get("labels") or [], "priority": (f.get("priority") or {}).get("name", "Medium"),
                         "status": "To Do", "comments": [], "assignee": a.get("accountId") or a.get("name"),
                         "parent": (f.get("parent") or {}).get("key")}
                    jira.issues[i["key"]] = i
                    jira.save()
                    return self.send(201, {"id": str(n), "key": i["key"]})
                m2 = re.match(r"^issue/([A-Z][A-Z0-9]+-\d+)(/comment|/transitions|/assignee)?$", path)
                if not m2 or m2.group(1) not in jira.issues:
                    return self.send(404, {"errorMessages": ["Issue does not exist"]})
                i, sub = jira.issues[m2.group(1)], m2.group(2)
                if not sub and method == "GET":
                    return self.send(200, jira.issue_json(i, v, "changelog" in (q.get("expand") or [""])[0]))
                if sub == "/comment" and method == "POST":
                    i["comments"].append({"author": "sdlc", "body": from_adf(body.get("body")) if v == "3" else body.get("body", "")})
                    jira.save()
                    return self.send(201, {"id": str(len(i["comments"]))})
                if sub == "/transitions" and method == "GET":
                    return self.send(200, {"transitions": [{"id": str(n), "name": s, "to": {"name": s}}
                                                           for n, s in enumerate(STATUSES) if s != i["status"]]})
                if sub == "/assignee" and method == "PUT":
                    i["assignee"] = body.get("accountId") or body.get("name")
                    jira.save()
                    return self.send(204)
                if sub == "/transitions" and method == "POST":
                    i["status"] = STATUSES[int(body["transition"]["id"])]
                    jira.save()
                    return self.send(204)
            return self.send(405, {"errorMessages": ["method not allowed"]})

        def do_GET(self):
            self.route("GET")

        def do_POST(self):
            self.route("POST")

        def do_PUT(self):
            self.route("PUT")
    return H


def serve(port, issues, state):
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(Jira(issues, state)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--issues", required=True)
    p.add_argument("--state")
    a = p.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(Jira(a.issues, a.state)))
    print(f"mock Jira on http://127.0.0.1:{a.port}", flush=True)
    srv.serve_forever()
