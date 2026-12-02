"""pm daily: per-person activity from Jira, GitHub and git, update messages from Teams, email and `pm daily post`,
verification of what each update claims, and the ranking."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PM_CLI = os.path.join(os.path.dirname(HERE), "pm", "core", "pm_cli.py")
sys.path.insert(0, HERE)
import mock_jira  # noqa: E402
import mock_smtp  # noqa: E402
import mock_sources  # noqa: E402
from test_jira_e2e import free_port, read  # noqa: E402

DAY = "2026-10-20"      # a Tuesday; the evidence window starts Monday 2026-10-19


def t(hhmm, day=DAY):
    return f"{day}T{hhmm}:00Z"


JIRA = {"issues": [
    {"key": "SHOP-1", "summary": "Order totals", "status": "Done", "assignee": "acc-priya",
     "history": [{"author": "acc-priya", "created": f"{DAY}T15:30:00.000+0000", "from": "In Progress", "to": "Done"}],
     "worklogs": [{"author": "acc-priya", "started": f"{DAY}T11:00:00.000+0000", "seconds": 10800}],
     "comments": [{"author": "Ravi Kumar", "author_id": "acc-ravi", "created": f"{DAY}T12:05:00.000+0000",
                   "body": "Looks good"}]},
    {"key": "SHOP-2", "summary": "Checkout layout bug", "status": "To Do", "assignee": "acc-ravi"},
]}
TEAMS_HTML = "<p>Yesterday: worked on SHOP-1 order totals</p><p>Today: SHOP-5 coupons</p><p>Blockers: none</p>"
RAVI_MAIL = (b"From: Ravi Kumar <ravi@shop.test>\r\nTo: updates@shop.test\r\nSubject: Daily update\r\n"
             b"Date: Tue, 20 Oct 2026 18:00:00 +0000\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n"
             b"Done:\r\n- Fixed the checkout layout bug SHOP-2\r\n- Reviewed PR #7\r\nPlan: more ui\r\n-- \r\nRavi\r\n")


class Daily(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pm-daily-")
        self.dir = os.path.join(self.tmp, "repo")
        os.makedirs(self.dir)
        fx = os.path.join(self.tmp, "jira.json")
        with open(fx, "w") as f:
            json.dump(JIRA, f)
        port = free_port()
        self.jira = mock_jira.serve(port, fx, os.path.join(self.tmp, "jira-state.json"))
        self.smtp = mock_smtp.serve()
        self.git("init", "-q", "-b", "main")
        self.commit("old work", "priya@shop.test", "2026-10-15T10:00:00Z")          # outside the window
        sha = self.commit("SHOP-1: order totals", "priya@shop.test", t("10:30"))
        self.data = {
            "github": {"shop/app": {
                "commits": [{"sha": sha, "author": {"login": "priya-gh"},
                             "commit": {"message": "SHOP-1: order totals", "author": {"email": "priya@shop.test", "date": t("10:30")}}},
                            {"sha": "abcdef1234567", "author": {"login": "stranger-gh"},
                             "commit": {"message": "drive-by", "author": {"email": "x@else.test", "date": t("11:00")}}}],
                "pulls": [{"number": 7, "title": "SHOP-1 order totals", "user": {"login": "priya-gh"},
                           "head": {"ref": "feature/SHOP-1"}, "created_at": t("10:00"), "merged_at": t("15:00"),
                           "updated_at": t("15:00")}],
                "reviews": {"7": [{"user": {"login": "ravi-gh"}, "state": "APPROVED", "submitted_at": t("12:00")}]}}},
            "teams": {"messages": [
                {"messageType": "message", "createdDateTime": t("09:00"), "from": {"user": {"id": "u-priya", "displayName": "Priya Shah"}},
                 "body": {"contentType": "html", "content": TEAMS_HTML}, "replies": []},
                {"messageType": "message", "createdDateTime": t("09:10"), "from": {"user": {"id": "u-x", "displayName": "Guest"}},
                 "body": {"contentType": "text", "content": "hello"}}],
                "users": {"u-priya": {"mail": "priya@shop.test"}}}}
        self.web = mock_sources.http_serve(self.data)
        self.imap = mock_sources.imap_serve([RAVI_MAIL])
        self.env = {**os.environ, "CLAUDE_PROJECT_DIR": self.dir, "TZ": "UTC", "SDLC_USER": "chandan@shop.test",
                    "JIRA_API_TOKEN": "t", "JIRA_EMAIL": "t@t", "GITHUB_TOKEN": "g",
                    "GITHUB_API_URL": self.web.url + "/github", "MS_LOGIN_URL": self.web.url + "/login",
                    "MS_GRAPH_URL": self.web.url + "/graph", "TEAMS_TENANT_ID": "ten", "TEAMS_CLIENT_ID": "cid",
                    "TEAMS_CLIENT_SECRET": "sec", "IMAP_USER": "updates@shop.test", "IMAP_PASSWORD": "pw"}
        for k in ("SDLC_AUTOPILOT", "JIRA_BASE_URL", "SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "GH_TOKEN"):
            self.env.pop(k, None)
        self.pm("init")
        cfgp = os.path.join(self.dir, ".pm", "config.json")
        cfg = json.loads(read(cfgp))
        cfg["jira"].update({"base_url": f"http://127.0.0.1:{port}", "project_key": "SHOP"})
        cfg["github"]["repos"] = ["shop/app"]
        cfg["messages"].update({"source": "teams,email", "teams_team_id": "team-1", "teams_channel_id": "19:abc",
                                "imap_host": "127.0.0.1", "imap_port": self.imap.server_address[1], "imap_security": "none"})
        cfg["pm"].update({"smtp_host": "127.0.0.1", "smtp_port": self.smtp.server_address[1], "smtp_security": "none",
                          "smtp_from": "pm@shop.test"})
        with open(cfgp, "w") as f:
            json.dump(cfg, f)
        self.pm("team", "add", "Chandan Pandey", "--email", "chandan@shop.test", "--role", "manager")
        self.pm("team", "add", "Priya Shah", "--email", "priya@shop.test", "--github", "priya-gh")
        self.pm("team", "add", "Ravi Kumar", "--email", "ravi@shop.test", "--github", "ravi-gh")

    def tearDown(self):
        for s in (self.jira, self.smtp, self.web, self.imap):
            s.shutdown()
            s.server_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, *args, env=None):
        return subprocess.run(["git", *args], cwd=self.dir, check=True, capture_output=True, text=True,
                              env={**os.environ, **(env or {})}).stdout.strip()

    def commit(self, msg, email, when):
        self.git("-c", "user.name=x", "-c", f"user.email={email}", "commit", "-q", "--allow-empty", "-m", msg,
                 env={"GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when})
        return self.git("rev-parse", "HEAD")

    def pm(self, *args, check=True, env=None):
        r = subprocess.run([sys.executable, PM_CLI, *args], cwd=self.dir, env={**self.env, **(env or {})},
                           capture_output=True, text=True)
        if check and r.returncode != 0:
            raise AssertionError(f"pm {args} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def test_run_verifies_and_ranks(self):
        out = self.pm("daily", "run", "--date", DAY).stdout
        d = json.loads(read(os.path.join(self.dir, ".pm", "daily", f"{DAY}.json")))
        self.assertEqual(d["errors"], {}, out)
        by = {r["handle"]: r for r in d["people"]}
        self.assertEqual([r["handle"] for r in d["people"]], ["priya", "ravi", "chandan"])
        p = by["priya"]
        self.assertEqual(p["counts"], {"commits": 1, "prs_opened": 1, "prs_merged": 1, "reviews": 0, "jira_done": 1,
                                       "jira_moved": 0, "jira_comments": 0, "worklog_hours": 3.0})   # one commit: git + GitHub
        self.assertEqual(p["verdict"], "verified")
        self.assertEqual([c["kind"] for c in p["claims"]], ["done", "plan"])     # "Blockers: none" is not a claim
        self.assertEqual(p["score"], 18.5)
        r = by["ravi"]
        self.assertEqual(r["verdict"], "partial")
        status = {c["text"]: c.get("status") for c in r["claims"] if c["kind"] == "done"}
        self.assertEqual(status, {"Fixed the checkout layout bug SHOP-2": "unverified", "Reviewed PR #7": "verified"})
        self.assertEqual((r["counts"]["reviews"], r["counts"]["jira_comments"]), (1, 1))
        self.assertNotIn("Ravi", r["message"])                                   # signature dropped
        self.assertEqual(by["chandan"]["verdict"], "no update")
        self.assertIn("github:stranger-gh", d["unknown"])
        self.assertIn("teams:u-x", d["unknown"])
        self.assertIn("✗ Fixed the checkout layout bug SHOP-2", out)
        self.assertEqual(self.imap.logins, ['updates@shop.test "pw"'])
        self.assertTrue(os.path.exists(os.path.join(self.dir, ".pm", "daily", f"{DAY}.html")))
        self.assertIn(".pm/daily/", read(os.path.join(self.dir, ".gitignore")))

        ranked = json.loads(self.pm("daily", "rank", "--date", DAY, "--days", "7", "--json").stdout)
        self.assertEqual(ranked["days"], [DAY])
        self.assertEqual([(x["handle"], x["verified"], x["claims"]) for x in ranked["people"]][:2],
                         [("priya", 1, 1), ("ravi", 1, 2)])
        self.assertIn("1. Priya Shah", self.pm("daily", "show", "--date", DAY).stdout)

    def test_unmentioned_work_and_local_post(self):
        self.data["teams"]["messages"] = []
        self.pm("daily", "post", "Done: helped with the release notes", "--date", DAY, env={"SDLC_USER": "priya@shop.test"})
        d = json.loads(self.pm("daily", "run", "--date", DAY, "--json").stdout)
        p = next(r for r in d["people"] if r["handle"] == "priya")
        self.assertEqual(p["verdict"], "unverified")
        self.assertIn("shop/app#7", [u["ref"] for u in p["unmentioned"]])
        self.assertIn("SHOP-1", [u["ref"] for u in p["unmentioned"]])

    def test_weights_and_missing_sources(self):
        cfgp = os.path.join(self.dir, ".pm", "config.json")
        cfg = json.loads(read(cfgp))
        cfg["daily"] = {"weights": {"prs_merged": 50}}
        with open(cfgp, "w") as f:
            json.dump(cfg, f)
        d = json.loads(self.pm("daily", "run", "--date", DAY, "--json", env={"GITHUB_TOKEN": "", "IMAP_PASSWORD": ""}).stdout)
        self.assertIn("GITHUB_TOKEN", d["errors"]["github"])
        self.assertIn("IMAP_USER", d["errors"]["messages (email)"])
        p = next(r for r in d["people"] if r["handle"] == "priya")
        self.assertEqual(p["counts"]["prs_merged"], 0)          # no GitHub, but git and Jira still count
        self.assertEqual((p["counts"]["commits"], p["counts"]["jira_done"]), (1, 1))
        d = json.loads(self.pm("daily", "run", "--date", DAY, "--json").stdout)
        self.assertEqual(next(r for r in d["people"] if r["handle"] == "priya")["breakdown"]["prs_merged"], 50)

    def test_slack_source(self):
        import datetime as dt
        when = dt.datetime(2026, 10, 20, 9, 0, tzinfo=dt.timezone.utc).timestamp()
        self.data["slack"] = {"messages": [{"user": "U1", "ts": f"{when:.6f}", "text": "Yesterday: merged <https://x/pull/7|PR #7>"},
                                           {"subtype": "channel_join", "user": "U2", "ts": f"{when:.6f}", "text": "joined"}],
                              "users": {"U1": {"real_name": "Priya", "profile": {"email": "priya@shop.test"}}}}
        cfgp = os.path.join(self.dir, ".pm", "config.json")
        cfg = json.loads(read(cfgp))
        cfg["messages"].update({"source": "slack", "channel": "C1"})
        with open(cfgp, "w") as f:
            json.dump(cfg, f)
        d = json.loads(self.pm("daily", "run", "--date", DAY, "--json",
                               env={"SLACK_BOT_TOKEN": "x", "SLACK_API_URL": self.web.url + "/slack"}).stdout)
        p = next(r for r in d["people"] if r["handle"] == "priya")
        self.assertEqual((p["verdict"], p["claims"][0]["prs"]), ("verified", ["7"]))

    def test_email_schedule_and_autopilot(self):
        out = self.pm("daily", "run", "--date", DAY, "--email").stdout
        self.assertIn("Sent \"[repo] Daily update 2026-10-20\" to chandan@shop.test", out)
        self.assertEqual(self.smtp.messages[0]["to"], ["chandan@shop.test"])
        self.assertIn("daily run --fetch --email", self.pm("daily", "schedule").stdout)
        hook = lambda cmd: subprocess.run(   # noqa: E731
            [sys.executable, PM_CLI, "hook", "pre"], input=json.dumps({"tool_input": {"command": cmd}}),
            env={**self.env, "SDLC_AUTOPILOT": "1"}, capture_output=True, text=True, cwd=self.dir).stdout
        self.assertIn("deny", hook("pm daily run --email"))
        self.assertIn("deny", hook("pm daily schedule --install"))
        self.assertEqual(hook("pm daily run"), "")


if __name__ == "__main__":
    unittest.main()
