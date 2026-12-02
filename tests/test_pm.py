"""Project manager plugin (pm/): team roster, owners, Jira create/assign, the report and the weekly email,
with and without the SDLC plugin's .sdlc/ data."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SDLC = os.path.join(PLUGIN, "core", "sdlc.py")
PM_CLI = os.path.join(PLUGIN, "pm", "core", "pm_cli.py")
sys.path.insert(0, HERE)
import mock_jira  # noqa: E402
import mock_smtp  # noqa: E402
from test_jira_e2e import free_port, read  # noqa: E402


class PM(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sdlc-pm-")
        self.dir = os.path.join(self.tmp, "repo")
        self.state = os.path.join(self.tmp, "jira-state.json")
        port = free_port()
        self.srv = mock_jira.serve(port, os.path.join(HERE, "fixtures", "jira_issues.json"), self.state)
        self.smtp = mock_smtp.serve()
        self.env = {**os.environ, "CLAUDE_PROJECT_DIR": self.dir, "JIRA_API_TOKEN": "t", "JIRA_EMAIL": "t@t",
                    "SDLC_USER": "chandan@shop.test"}
        for k in ("SDLC_WORKFLOWS_DIR", "SDLC_AUTOPILOT", "JIRA_BASE_URL", "SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"):
            self.env.pop(k, None)
        os.makedirs(self.dir)
        self.git("init", "-q", "-b", "main")
        self.sdlc("setup", "--primary", "main", "--test-cmd", "true", "--no-ci", "--jira-url", f"http://127.0.0.1:{port}",
                  "--jira-project", "SHOP")
        self.pm("init")
        cfgp = os.path.join(self.dir, ".pm", "config.json")
        cfg = json.loads(read(cfgp))
        cfg["pm"].update({"smtp_host": "127.0.0.1", "smtp_port": self.smtp.server_address[1], "smtp_security": "none",
                          "smtp_from": "pm@shop.test"})
        with open(cfgp, "w") as f:
            json.dump(cfg, f)
        self.commit("chore: setup", "chandan@shop.test")
        self.pm("team", "add", "Chandan Pandey", "--email", "chandan@shop.test", "--role", "manager")
        self.pm("team", "add", "Priya Shah", "--email", "priya@shop.test", "--team", "backend", "--areas", "orders,shipping")
        self.pm("team", "add", "Ravi Kumar", "--email", "ravi@shop.test", "--team", "frontend", "--areas", "ui")

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.smtp.shutdown()
        self.smtp.server_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.dir, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, msg, email):
        self.git("add", "-A")
        self.git("-c", "user.name=x", "-c", f"user.email={email}", "commit", "-q", "--allow-empty", "-m", msg)

    def sdlc(self, *args, check=True, user=None, env=None):
        e = {**self.env, **(env or {}), **({"SDLC_USER": user} if user else {})}
        r = subprocess.run([sys.executable, SDLC, *args], cwd=self.dir, env=e, capture_output=True, text=True)
        if check and r.returncode != 0:
            raise AssertionError(f"sdlc {args} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def pm(self, *args, check=True, user=None, env=None):
        e = {**self.env, **(env or {}), **({"SDLC_USER": user} if user else {})}
        r = subprocess.run([sys.executable, PM_CLI, *args], cwd=self.dir, env=e, capture_output=True, text=True)
        if check and r.returncode != 0:
            raise AssertionError(f"pm {args} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def team(self):
        return json.loads(read(os.path.join(self.dir, ".pm", "team.json")))["people"]

    def issue(self, key):
        return next(i for i in json.loads(read(self.state)) if i["key"] == key)

    def test_roster(self):
        people = self.team()
        self.assertEqual(sorted(people), ["chandan", "priya", "ravi"])
        self.assertEqual(people["priya"]["jira_id"], "acc-priya")       # linked from Jira by email
        self.assertEqual(people["priya"]["areas"], ["orders", "shipping"])
        self.assertEqual(people["chandan"]["jira_id"], "")                # no such Jira user
        self.assertNotEqual(self.pm("team", "add", "Priya Other", "--email", "PRIYA@shop.test", check=False).returncode, 0)
        self.assertIn("chandan", self.pm("team", "whoami").stdout)
        self.pm("team", "set", "ravi", "--role", "lead", "--git-email", "ravi@home.test")
        self.assertEqual(self.team()["ravi"]["role"], "lead")
        self.pm("team", "remove", "Ravi Kumar")
        self.assertFalse(self.team()["ravi"]["active"])
        self.assertIn("(inactive)", self.pm("team", "list").stdout)

    def test_owner_from_start_and_assign(self):
        self.sdlc("new", "Show order totals", user="priya@shop.test")
        self.sdlc("start", "REQ-001", user="priya@shop.test")
        req = os.path.join(self.dir, ".sdlc/requirements/REQ-001.md")
        self.assertIn("owner: priya@shop.test", read(req))       # SDLC records the email; pm maps it to Priya
        log = [json.loads(l) for l in read(os.path.join(self.dir, ".sdlc/changelog/REQ-001.jsonl")).splitlines()]
        self.assertTrue(all(e["user"] == "priya@shop.test" for e in log))
        self.pm("assign", "REQ-001", "ravi")
        self.assertIn("owner: ravi", read(req))
        out = self.pm("assign", "SHOP-1", "Priya").stdout
        self.assertIn("Jira SHOP-1 assigned to Priya Shah", out)
        self.assertEqual(self.issue("SHOP-1")["assignee"], "acc-priya")
        out = self.pm("assign", "SHOP-2", "chandan").stdout
        self.assertIn("has no Jira id", out)

    def test_pick_takes_owner_from_jira_assignee(self):
        self.pm("jira", "assign", "SHOP-1", "ravi")
        self.sdlc("pick", "SHOP-1", "--no-git")
        self.assertIn("owner: acc-ravi", read(os.path.join(self.dir, ".sdlc/requirements/SHOP-1.md")))
        self.assertIn("SHOP-1 (", self.pm("status").stdout.split("Ravi Kumar")[1].splitlines()[0])

    def test_jira_create(self):
        out = self.pm("jira", "create", "Add a coupon field", "--type", "Story", "--assignee", "priya",
                        "--label", "ai-ready", "--description", "Customers can enter a coupon.").stdout
        self.assertIn("Created SHOP-4", out)
        i = self.issue("SHOP-4")
        self.assertEqual((i["assignee"], i["type"], i["labels"]), ("acc-priya", "Story", ["ai-ready"]))
        self.assertIn("coupon", i["description"])
        self.assertIn("acc-ravi", self.pm("jira", "users", "ravi").stdout)

    def build_week(self):
        self.sdlc("new", "Order totals", user="priya@shop.test")
        self.sdlc("start", "REQ-001", user="priya@shop.test")
        self.sdlc("check", "REQ-001", "AC1", user="priya@shop.test", check=False)
        self.commit("feat(REQ-001): totals", "priya@shop.test")
        self.commit("chore: tidy", "stranger@else.test")
        self.sdlc("new", "Blocked thing", user="ravi@shop.test")
        self.pm("assign", "REQ-002", "ravi")
        req2 = os.path.join(self.dir, ".sdlc/requirements/REQ-002.md")
        with open(req2) as f:
            text = f.read().replace("status: draft", "status: blocked")
        with open(req2, "w") as f:
            f.write(text)
        self.sdlc("new", "Nobody owns me", user="nobody@else.test")
        self.pm("jira", "assign", "SHOP-2", "ravi")

    def test_status_and_report(self):
        self.build_week()
        st = self.pm("status").stdout
        self.assertIn("Priya Shah", st)
        self.assertIn("REQ-001 (active", st)
        self.assertIn("SHOP-2 (Jira)", st)
        self.assertIn("(no owner)", st)
        d = json.loads(self.pm("report", "--json").stdout)
        pr = d["people"]["priya"]
        self.assertEqual(len(pr["commits"]), 1)
        self.assertEqual(pr["acs"], 1)
        self.assertEqual([i["id"] for i in d["blocked"]], ["REQ-002"])
        self.assertEqual([i["id"] for i in d["unassigned"]], ["REQ-003"])
        self.assertIn("stranger@else.test", d["unknown_authors"])
        self.assertIn("has nothing assigned", " ".join(d["people"]["chandan"]["flags"]))
        out = self.pm("report").stdout
        self.assertIn("## Needs attention", out)
        self.assertIn("REQ-002 is blocked", out)
        self.assertIn("| Priya Shah | developer |", out)
        reports = os.listdir(os.path.join(self.dir, ".pm", "reports"))
        self.assertTrue(any(r.endswith("-team.html") for r in reports))
        self.assertIn(".pm/reports/", read(os.path.join(self.dir, ".gitignore")))

    def test_email(self):
        self.build_week()
        out = self.pm("email", "--dry-run").stdout
        self.assertIn("would email chandan@shop.test", out)
        self.assertEqual(self.smtp.messages, [])
        out = self.pm("email", "--to", "team:backend", "--to", "boss@shop.test").stdout
        self.assertIn("Sent", out)
        m = self.smtp.messages[0]
        self.assertEqual(sorted(m["to"]), ["boss@shop.test", "priya@shop.test"])
        self.assertIn("Team progress", m["data"])
        self.assertIn("text/html", m["data"])
        self.pm("team", "set", "chandan", "--role", "developer")
        r = self.pm("email", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Nobody to send to", r.stderr)

    def test_next_and_suggest(self):
        self.build_week()
        out = self.pm("next", "ravi").stdout
        self.assertIn("REQ-002", out)
        self.assertIn("/sdlc:pick SHOP-2", out)
        self.assertIn("Nothing assigned", self.pm("next").stdout)      # chandan
        out = self.pm("suggest", "SHOP-1").stdout                      # "...order total including shipping"
        self.assertEqual(out.splitlines()[1].split()[0], "priya")

    def test_schedule_prints_cron_line(self):
        out = self.pm("schedule", "--day", "fri", "--hour", "17").stdout
        self.assertIn("0 17 * * 5", out)
        self.assertIn("pm_cli.py email --fetch", out)

    def hook(self, script, kind, data, env=None):
        return subprocess.run([sys.executable, script, "hook", kind], cwd=self.dir, input=json.dumps(data), text=True,
                              capture_output=True, env={**self.env, **(env or {})}).stdout

    def test_autopilot_cannot_create_or_email(self):
        data = {"tool_name": "Bash", "tool_input": {"command": "pm jira create \"x\" --assignee priya"}}
        self.assertIn("deny", self.hook(PM_CLI, "pre", data, {"SDLC_AUTOPILOT": "1"}))
        self.assertNotIn("deny", self.hook(PM_CLI, "pre", data))                     # a person is there to confirm
        data["tool_input"]["command"] = "pm email --dry-run"
        self.assertNotIn("deny", self.hook(PM_CLI, "pre", data, {"SDLC_AUTOPILOT": "1"}))
        data["tool_input"]["command"] = "npm email x"
        self.assertNotIn("deny", self.hook(PM_CLI, "pre", data, {"SDLC_AUTOPILOT": "1"}))

    def test_agent_session_hooks(self):
        agent = {"agent_type": "pm:project-manager", "session_id": "s"}
        out = self.hook(PM_CLI, "session", agent)
        self.assertIn("Project manager session", out)
        self.assertIn("talking to Chandan Pandey (manager)", out)
        self.assertEqual(self.hook(PM_CLI, "session", {"session_id": "s"}), "")     # normal sessions: pm stays quiet
        self.assertEqual(self.hook(SDLC, "session", agent), "")                  # and SDLC stays out of the PM session
        self.assertEqual(self.hook(SDLC, "prompt", {**agent, "prompt": "hi"}), "")
        self.assertIn("SDLC context", self.hook(SDLC, "session", {"session_id": "s"}))

    def test_core_copy_in_sync(self):
        for name in ("sdlc.py", "workflow.py", "usage.py", "pack.py"):
            self.assertEqual(read(os.path.join(PLUGIN, "core", name)), read(os.path.join(PLUGIN, "pm", "core", name)),
                             f"pm/core/{name} is stale: run python3 tools/sync_pm_core.py")


class PMWithoutSDLC(unittest.TestCase):
    """The pm plugin on a project that doesn't use the SDLC plugin: git and Jira only, and no .sdlc/ is created."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pm-only-")
        self.env = {**os.environ, "SDLC_USER": "chandan@shop.test"}
        for k in ("CLAUDE_PROJECT_DIR", "JIRA_API_TOKEN", "JIRA_BASE_URL", "SDLC_AUTOPILOT"):
            self.env.pop(k, None)
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=self.dir, check=True)
        for email in ("chandan@shop.test", "priya@shop.test", "priya@shop.test"):
            subprocess.run(["git", "-c", "user.name=x", "-c", f"user.email={email}", "commit", "-q", "--allow-empty",
                            "-m", "work"], cwd=self.dir, check=True)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def pm(self, *args):
        r = subprocess.run([sys.executable, PM_CLI, *args], cwd=self.dir, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_git_only(self):
        self.pm("team", "add", "Chandan Pandey", "--email", "chandan@shop.test", "--role", "manager")
        self.pm("team", "add", "Priya Shah", "--email", "priya@shop.test")
        self.assertTrue(os.path.exists(os.path.join(self.dir, ".pm", "team.json")))
        self.assertFalse(os.path.exists(os.path.join(self.dir, ".sdlc")))
        d = json.loads(self.pm("report", "--json"))
        self.assertEqual(len(d["people"]["priya"]["commits"]), 2)
        self.assertIn("Jira not configured", d["jira_note"])
        self.assertIn("Nothing assigned", self.pm("next"))
        self.assertFalse(os.path.exists(os.path.join(self.dir, ".sdlc")))


if __name__ == "__main__":
    unittest.main()
