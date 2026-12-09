"""Jira round trip against tests/mock_jira.py, and ship to a local bare remote with a fake `gh`."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tc_helper import write_testcases  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SDLC = os.path.join(PLUGIN, "core", "sdlc.py")
sys.path.insert(0, HERE)
import mock_jira  # noqa: E402


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def read(p):
    with open(p) as f:
        return f.read()


class JiraRoundTrip(unittest.TestCase):
    api = "3"

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sdlc-jira-")
        self.dir = os.path.join(self.tmp, "repo")
        self.state = os.path.join(self.tmp, "jira-state.json")
        port = free_port()
        self.srv = mock_jira.serve(port, os.path.join(HERE, "fixtures", "jira_issues.json"), self.state)
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        shutil.copy(os.path.join(HERE, "fake_gh"), os.path.join(bindir, "gh"))
        os.chmod(os.path.join(bindir, "gh"), 0o755)
        self.ghlog = os.path.join(self.tmp, "gh.log")
        self.env = {**os.environ, "CLAUDE_PROJECT_DIR": self.dir, "JIRA_API_TOKEN": "test-token",
                    "JIRA_EMAIL": "test@example.com", "PATH": bindir + os.pathsep + os.environ["PATH"],
                    "FAKE_GH_LOG": self.ghlog}
        for k in ("SDLC_WORKFLOWS_DIR", "SDLC_AUTOPILOT", "JIRA_BASE_URL"):
            self.env.pop(k, None)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", os.path.join(self.tmp, "origin.git")], check=True)
        os.makedirs(self.dir)
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", os.path.join(self.tmp, "origin.git"))
        self.sdlc("setup", "--primary", "main", "--test-cmd", "true", "--no-ci", "--jira-url", f"http://127.0.0.1:{port}",
                  "--jira-project", "SHOP", *(["--jira-server"] if self.api == "2" else []))
        self.commit("chore: setup")
        self.git("push", "-q", "-u", "origin", "main")

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.dir, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, msg):
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", msg)

    def sdlc(self, *args, check=True):
        r = subprocess.run([sys.executable, SDLC, *args], cwd=self.dir, env=self.env, capture_output=True, text=True)
        if check and r.returncode != 0:
            raise AssertionError(f"sdlc {args} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def issue(self, key):
        return next(i for i in json.loads(read(self.state)) if i["key"] == key)

    def test_check_and_next(self):
        self.assertIn("Jira OK", self.sdlc("jira", "check").stdout)
        out = self.sdlc("jira", "next").stdout
        self.assertIn("SHOP-1", out)
        self.assertIn("SHOP-2", out)
        self.assertNotIn("SHOP-3", out)

    def test_pick_reads_criteria_and_starts(self):
        out = self.sdlc("pick", "SHOP-1").stdout
        self.assertIn("READY", out)
        req = read(os.path.join(self.dir, ".sdlc/requirements/SHOP-1.md"))
        self.assertIn("AC3: An unknown order id returns 404", req)
        self.assertEqual(self.issue("SHOP-1")["status"], "In Progress")
        self.assertTrue(self.git("branch", "--show-current").startswith("feature/SHOP-1"))

    def test_bug_gets_fix_branch(self):
        self.sdlc("pick", "SHOP-2")
        self.assertTrue(self.git("branch", "--show-current").startswith("fix/SHOP-2"))

    def test_thin_ticket_is_not_ready_and_escalates(self):
        r = self.sdlc("pick", "SHOP-3", check=False)
        self.assertEqual(r.returncode, 2)
        r = self.sdlc("escalate", "SHOP-3", "Proposed criteria: ... Please confirm.", check=False)
        self.assertEqual(r.returncode, 3)                     # 3 = a human is needed: the caller stops
        i = self.issue("SHOP-3")
        self.assertEqual(i["status"], "Blocked")
        self.assertIn("Proposed criteria", i["comments"][-1]["body"])

    def test_ship_pushes_opens_pr_and_updates_jira(self):
        self.sdlc("pick", "SHOP-2")
        p = os.path.join(self.dir, ".sdlc/requirements/SHOP-2.md")
        text = read(p).replace("- [ ] AC1:", "- [x] AC1:").replace(
            "scope:                   # filled in by the agent after reading the code", "scope:\n  - src/orders/**")
        with open(p, "w") as f:
            f.write(text)
        os.remove(os.path.join(self.dir, ".sdlc/scenarios/SHOP-2.feature"))
        os.makedirs(os.path.join(self.dir, "src/orders"))
        with open(os.path.join(self.dir, "src/orders/total.js"), "w") as f:
            f.write("module.exports = items => items.reduce((s, i) => s + Number(i.price), 0)\n")
        write_testcases(self.dir, "SHOP-2")
        self.commit("fix(orders): SHOP-2 convert prices")
        out = self.sdlc("ship", "SHOP-2").stdout
        self.assertIn("SHIPPED SHOP-2: https://github.com/appzlogic/demo/pull/1", out)
        self.assertIn("gh pr create --base main --title SHOP-2:", read(self.ghlog))
        remote = subprocess.run(["git", "--git-dir", os.path.join(self.tmp, "origin.git"), "branch"],
                                capture_output=True, text=True).stdout
        self.assertIn("fix/SHOP-2", remote)
        i = self.issue("SHOP-2")
        self.assertEqual(i["status"], "In Review")
        self.assertIn("pull/1", i["comments"][-1]["body"])


class JiraRoundTripServer(JiraRoundTrip):
    """Same round trip against Jira Server / Data Center (REST v2, plain-text bodies)."""
    api = "2"


if __name__ == "__main__":
    unittest.main()
