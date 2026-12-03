"""Workspace mode: a parent folder with several git repos worked as one project."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tc_helper import write_testcases  # noqa: E402

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDLC = os.path.join(PLUGIN, "core", "sdlc.py")


class Workspace(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sdlc-ws-")
        self.env = {**os.environ, "CLAUDE_PROJECT_DIR": self.dir}
        for name in ("backend", "frontend"):
            d = os.path.join(self.dir, name)
            os.makedirs(os.path.join(d, "tests"))
            self.git(d, "init", "-q", "-b", "main")
            self.git(d, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init")
        self.out = self.sdlc("init").stdout
        self.sdlc("workspace", "add", "backend", "backend", "--test-cmd", "echo REQ-001:S1; test -f ok")
        self.sdlc("workspace", "add", "frontend", "frontend", "--test-cmd", "echo REQ-001:S1; test -f ok")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def git(self, d, *args):
        return subprocess.run(["git", *args], cwd=d, check=True, capture_output=True, text=True).stdout.strip()

    def sdlc(self, *args, check=True):
        r = subprocess.run([sys.executable, SDLC, *args], cwd=self.dir, env=self.env, capture_output=True, text=True)
        if check and r.returncode != 0:
            raise AssertionError(f"sdlc {args} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def hook(self, kind, data):
        r = subprocess.run([sys.executable, SDLC, "hook", kind], cwd=self.dir, env=self.env, input=json.dumps(data),
                           capture_output=True, text=True)
        out = r.stdout.strip()
        return json.loads(out) if out.startswith("{") else out

    def deny(self, cmd, cwd=None):
        out = self.hook("pre", {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": cwd or self.dir})
        return out["hookSpecificOutput"]["permissionDecisionReason"] if isinstance(out, dict) else None

    def make_req(self):
        self.sdlc("new", "Show order total", "--scope", "backend/src/**", "frontend/src/**")

    def test_init_detects_child_repos(self):
        self.assertIn("found git repos backend, frontend", self.out)
        out = self.sdlc("workspace", "list").stdout
        self.assertIn("backend", out)
        self.assertIn("frontend", out)

    def test_guard_checks_branch_of_repo_command_runs_in(self):
        self.assertIn("protected branch 'main' in backend", self.deny("git push", os.path.join(self.dir, "backend")))
        self.assertIn("protected branch 'main' in frontend", self.deny("cd frontend && git commit -m x"))
        self.assertIn("in backend", self.deny("git -C backend push origin HEAD"))
        self.make_req()
        self.sdlc("start", "REQ-001", "--branch")
        self.assertIsNone(self.deny("git push -u origin HEAD", os.path.join(self.dir, "backend")))
        self.assertIsNone(self.deny("cd frontend && git commit -m 'feat: REQ-001 x'"))

    def test_start_creates_branch_in_each_touched_repo(self):
        self.make_req()
        out = self.sdlc("start", "REQ-001", "--branch").stdout
        self.assertIn("backend: feature/REQ-001", out)
        self.assertIn("frontend: feature/REQ-001", out)
        for name in ("backend", "frontend"):
            self.assertTrue(self.git(os.path.join(self.dir, name), "branch", "--show-current").startswith("feature/REQ-001"))

    def test_events_carry_the_repo_branch(self):
        self.make_req()
        self.sdlc("start", "REQ-001", "--branch")
        with open(os.path.join(self.dir, ".sdlc/changelog/REQ-001.jsonl")) as f:
            last = [json.loads(l) for l in f][-1]
        self.assertTrue(last["branch"].startswith("feature/REQ-001"), last)

    def test_start_only_touches_named_repos(self):
        self.sdlc("new", "Backend only", "--scope", "backend/src/**")
        out = self.sdlc("start", "REQ-001", "--branch").stdout
        self.assertNotIn("frontend", out)
        self.assertEqual(self.git(os.path.join(self.dir, "frontend"), "branch", "--show-current"), "main")

    def test_scope_guard_uses_workspace_paths(self):
        self.make_req()
        self.sdlc("start", "REQ-001")
        ok = self.hook("pre", {"tool_name": "Write", "tool_input": {"file_path": f"{self.dir}/frontend/src/a.ts"}})
        self.assertEqual(ok, "")
        bad = self.hook("pre", {"tool_name": "Write", "tool_input": {"file_path": f"{self.dir}/frontend/lib/a.ts"}})
        self.assertIn("outside the scope", bad["hookSpecificOutput"]["permissionDecisionReason"])

    def test_test_check_runs_per_repo(self):
        sys.path.insert(0, os.path.join(PLUGIN, "core"))
        self.make_req()
        open(os.path.join(self.dir, "backend", "ok"), "w").close()
        code = ("import os,sys,json; sys.argv=['sdlc']; os.environ['CLAUDE_PROJECT_DIR']=%r; sys.path.insert(0,%r); "
                "import sdlc, workflow as wf; a={'req':'REQ-001'}; "
                "print(json.dumps([wf.run_check(sdlc,a,{'check':'command','run':'{test_command}'}), "
                "wf.run_check(sdlc,a,{'check':'command','run':'{test_command}','expect_fail':True})]))"
                % (self.dir, os.path.join(PLUGIN, "core")))
        r = subprocess.run([sys.executable, "-c", code], cwd=self.dir, env=self.env, capture_output=True, text=True)
        (ok, msg), (ok_fail, _) = json.loads(r.stdout)
        self.assertFalse(ok)
        self.assertIn("backend [ok]", msg)
        self.assertIn("frontend [NO]", msg)
        self.assertTrue(ok_fail)

    def test_ship_dry_run_one_pr_per_repo(self):
        self.make_req()
        self.sdlc("start", "REQ-001", "--branch")
        req = os.path.join(self.dir, ".sdlc/requirements/REQ-001.md")
        with open(req) as f:
            text = f.read().replace("- [ ] AC1: ...", "- [x] AC1: total shown").replace("- [ ] AC2: ...\n", "")
        with open(req, "w") as f:
            f.write(text)
        with open(os.path.join(self.dir, ".sdlc/scenarios/REQ-001.feature"), "w") as f:
            f.write("Feature: x\n")
        for name in ("backend", "frontend"):
            self.sdlc("workspace", "add", name, name, "--test-cmd", "true")
            d = os.path.join(self.dir, name)
            os.makedirs(os.path.join(d, "src"))
            open(os.path.join(d, "src/x.txt"), "w").close()
            self.git(d, "add", "src/x.txt")
            self.git(d, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "feat: REQ-001 x")
        write_testcases(self.dir, "REQ-001")
        r = self.sdlc("ship", "REQ-001", "--dry-run", check=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("in backend and open PR into main", r.stdout)
        self.assertIn("in frontend and open PR into main", r.stdout)

    def test_session_context_lists_repos(self):
        self.assertIn("backend [main]", self.hook("session", {}))


if __name__ == "__main__":
    unittest.main()
