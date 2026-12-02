"""Stand-ins for the daily update's sources, for tests. Standard library only.

http_serve(data): one HTTP server for GitHub REST (GITHUB_API_URL=<url>/github), Microsoft identity + Graph
(MS_LOGIN_URL=<url>/login, MS_GRAPH_URL=<url>/graph) and Slack (SLACK_API_URL=<url>/slack), answering from `data`:
    {"github": {"owner/repo": {"commits": [...], "pulls": [...], "reviews": {"7": [...]}}},
     "teams": {"messages": [...], "users": {"id": {"mail": ...}}},
     "slack": {"messages": [...], "users": {"U1": {"profile": {"email": ...}}}}}
GitHub ignores since/until (the code filters by time); requests are recorded in `server.requests`.
imap_serve(mails): a plain-text IMAP server (LOGIN, SELECT, SEARCH returns every mail, FETCH, LOGOUT) over raw RFC 822
bytes; `server.logins` records the logins.
"""
import json
import re
import socketserver
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def http_serve(data):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body):
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if re.match(r"^/login/[^/]+/oauth2/v2.0/token$", self.path):
                return self.send(200, {"access_token": "tok", "token_type": "Bearer"})
            self.send(404, {})

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(u.query)
            srv.requests.append(u.path)
            auth = self.headers.get("Authorization", "")
            if not auth.startswith("Bearer "):
                return self.send(401, {"message": "no token"})
            m = re.match(r"^/github/repos/([^/]+/[^/]+)/(commits|pulls)(?:/(\d+)/reviews)?$", u.path)
            if m:
                repo = data.get("github", {}).get(m.group(1))
                if repo is None:
                    return self.send(404, {"message": "Not Found"})
                if m.group(3):
                    return self.send(200, repo.get("reviews", {}).get(m.group(3), []))
                rows = repo.get(m.group(2), [])
                page, per = int((q.get("page") or ["1"])[0]), int((q.get("per_page") or ["30"])[0])
                return self.send(200, rows[(page - 1) * per: page * per])
            if re.match(r"^/graph/teams/[^/]+/channels/[^/]+/messages$", u.path):
                return self.send(200, {"value": data.get("teams", {}).get("messages", [])})
            m = re.match(r"^/graph/users/([^/]+)$", u.path)
            if m:
                usr = data.get("teams", {}).get("users", {}).get(urllib.parse.unquote(m.group(1)))
                return self.send(200, usr) if usr else self.send(404, {"error": {"code": "Request_ResourceNotFound"}})
            if u.path == "/slack/conversations.history":
                return self.send(200, {"ok": True, "messages": data.get("slack", {}).get("messages", [])})
            if u.path == "/slack/users.info":
                usr = data.get("slack", {}).get("users", {}).get((q.get("user") or [""])[0])
                return self.send(200, {"ok": True, "user": usr} if usr else {"ok": False, "error": "user_not_found"})
            self.send(404, {"message": "not found"})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.requests = []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    srv.url = f"http://127.0.0.1:{srv.server_address[1]}"
    return srv


class Imap(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def imap_serve(mails):
    class H(socketserver.StreamRequestHandler):
        def say(self, s):
            self.wfile.write(s if isinstance(s, bytes) else (s + "\r\n").encode())

        def handle(self):
            self.say("* OK mock imap ready")
            while True:
                line = self.rfile.readline().decode(errors="replace").strip()
                if not line:
                    return
                tag, cmd, *rest = line.split(" ", 2) + [""]
                cmd, arg = cmd.upper(), rest[0]
                if cmd == "CAPABILITY":
                    self.say("* CAPABILITY IMAP4rev1 AUTH=PLAIN")
                elif cmd == "LOGIN":
                    srv.logins.append(arg)
                elif cmd in ("SELECT", "EXAMINE"):
                    self.say(f"* {len(mails)} EXISTS")
                    self.say("* FLAGS (\\Seen)")
                elif cmd == "SEARCH":
                    self.say("* SEARCH " + " ".join(str(i + 1) for i in range(len(mails))))
                elif cmd == "FETCH":
                    raw = mails[int(arg.split()[0]) - 1]
                    self.say(f"* {arg.split()[0]} FETCH (BODY[] {{{len(raw)}}}")
                    self.say(raw)
                    self.say(")")
                elif cmd == "LOGOUT":
                    self.say("* BYE")
                    self.say(f"{tag} OK LOGOUT completed")
                    return
                self.say(f"{tag} OK {cmd} completed")

    srv = Imap(("127.0.0.1", 0), H)
    srv.logins = []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
