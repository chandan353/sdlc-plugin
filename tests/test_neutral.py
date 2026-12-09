"""Tool-neutral layers: rules file, git hooks, PR check, CI install. Run: python3 -m unittest discover -s tests"""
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
ID = ["-c", "user.name=t", "-c", "user.email=t@t"]


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sdlc-neutral-")
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "SDLC_AGENT", "GITHUB_STEP_SUMMARY",
                                                                  "GITHUB_HEAD_REF", "SDLC_BRANCH")}
        self.env = {**env, "CLAUDE_PROJECT_DIR": self.dir, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        self.git("init", "-q", "-b", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "init")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def git(self, *args, check=True, cwd=None, input=None):
        r = subprocess.run(["git", *ID, *args], cwd=cwd or self.dir, env=getattr(self, "env", None),
                           capture_output=True, text=True, input=input)
        if check and r.returncode != 0:
            raise AssertionError(f"git {args} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def sdlc(self, *args, check=True, env=None):
        r = subprocess.run([sys.executable, SDLC, *args], cwd=self.dir, env={**self.env, **(env or {})},
                           capture_output=True, text=True)
        if check and r.returncode != 0:
            raise AssertionError(f"sdlc {args} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def write(self, rel, text):
        p = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def read(self, rel):
        with open(os.path.join(self.dir, rel)) as f:
            return f.read()

    def make_req(self, ticked=False):
        self.sdlc("new", "Email login", "--scope", "src/**", "test/**")
        p = ".sdlc/requirements/REQ-001.md"
        mark = "x" if ticked else " "
        self.write(p, self.read(p).replace("- [ ] AC1: ...", f"- [{mark}] AC1: user can log in")
                   .replace("- [ ] AC2: ...\n", ""))
        self.sdlc("start", "REQ-001", "--branch")


class TestRules(Base):
    def test_writes_and_updates_block_in_place(self):
        self.sdlc("init")
        self.write("AGENTS.md", "# Our notes\nKeep this.\n")
        out = self.sdlc("rules").stdout
        self.assertIn("updated: AGENTS.md", out)
        text = self.read("AGENTS.md")
        self.assertIn("Keep this.", text)
        self.assertIn("sdlc pick <JIRA-KEY>", text)
        self.assertIn("`main`", text)                       # protected branches come from config
        self.assertIn("unchanged", self.sdlc("rules").stdout)
        self.assertEqual(text.count("sdlc:rules:start"), 1)

    def test_extra_rules_files(self):
        self.sdlc("init")
        self.sdlc("rules", "--file", "AGENTS.md", "--file", ".agent/rules/sdlc.md")
        self.assertIn("SDLC rules", self.read(".agent/rules/sdlc.md"))


class TestGitHooks(Base):
    def setUp(self):
        super().setUp()
        self.sdlc("init")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "sdlc init")

    def hooks(self):
        return os.path.join(self.dir, ".git", "hooks")

    def test_install_keeps_existing_hook_and_chains_it(self):
        self.write(".git/hooks/pre-commit", "#!/bin/sh\necho mine > mine.txt\n")
        os.chmod(os.path.join(self.hooks(), "pre-commit"), 0o755)
        out = self.sdlc("hooks", "install").stdout
        self.assertIn("installed pre-commit", out)
        self.assertTrue(os.path.exists(os.path.join(self.hooks(), "pre-commit.local")))
        self.assertIn("installed", self.sdlc("hooks", "status").stdout)
        self.make_req()
        self.write("src/a.js", "x")
        self.git("add", "src/a.js")
        self.git("commit", "-q", "-m", "feat: REQ-001 a")
        self.assertTrue(os.path.exists(os.path.join(self.dir, "mine.txt")))
        self.sdlc("hooks", "uninstall")
        self.assertIn("mine", self.read(".git/hooks/pre-commit"))

    def test_commit_on_protected_branch_is_blocked(self):
        self.sdlc("hooks", "install")
        self.write("src/a.js", "x")
        self.git("add", "src/a.js")
        r = self.git("commit", "-q", "-m", "x", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("protected branch", r.stderr)

    def test_scope_and_secrets(self):
        self.sdlc("hooks", "install")
        self.make_req()
        self.write("src/a.js", "x")
        self.git("add", "src/a.js")
        self.git("commit", "-q", "-m", "feat: REQ-001 in scope")
        self.write("lib/b.js", "x")
        self.git("add", "lib/b.js")
        r = self.git("commit", "-q", "-m", "out of scope", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("outside the scope of REQ-001", r.stderr)
        self.git("reset", "-q")
        self.write(".env", "SECRET=1")
        self.git("add", "-f", ".env")
        r = self.git("commit", "-q", "-m", "env", check=False)
        self.assertIn("holds secrets", r.stderr)
        events = [json.loads(l) for l in self.read(".sdlc/changelog/REQ-001.jsonl").splitlines()]
        self.assertIn("out_of_scope", [e.get("rule") for e in events if e.get("event") == "guard_denied"])

    def test_warn_mode_lets_the_commit_through(self):
        cfg = json.loads(self.read(".sdlc/config.json"))
        cfg["mode"] = "warn"
        self.write(".sdlc/config.json", json.dumps(cfg))
        self.sdlc("hooks", "install")
        self.make_req()
        self.write("lib/b.js", "x")
        self.git("add", "lib/b.js")
        r = self.git("commit", "-q", "-m", "warned")
        self.assertIn("sdlc warning", r.stderr)

    def test_push_to_protected_branch_is_blocked(self):
        remote = tempfile.mkdtemp(prefix="sdlc-remote-")
        try:
            subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
            self.git("remote", "add", "origin", remote)
            self.sdlc("hooks", "install")
            r = self.git("push", "-q", "origin", "main", check=False)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("protected branch 'main'", r.stderr)
            self.make_req()
            self.git("push", "-q", "origin", "HEAD")         # a work branch pushes fine
        finally:
            shutil.rmtree(remote, ignore_errors=True)


class TestCheckPr(Base):
    def setUp(self):
        super().setUp()
        self.sdlc("init")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "sdlc init")

    def test_passes_when_ticked_in_scope_with_tests(self):
        self.make_req(ticked=True)
        write_testcases(self.dir, "REQ-001")
        self.write("src/a.js", "x")
        self.write("test/a.test.js", "x")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "feat: REQ-001 a\n\nAgent: codex")
        summary = os.path.join(self.dir, "summary.md")
        r = self.sdlc("check-pr", "--base", "main", "--summary", summary)
        self.assertIn("| Acceptance criteria | pass | 1 of 1 ticked |", r.stdout)
        self.assertIn("Commits by tool: codex 1", r.stdout)
        self.assertIn("sdlc PR check for REQ-001", self.read("summary.md"))

    def test_fails_on_open_criteria_missing_tests_and_scope(self):
        self.make_req()
        self.write("lib/b.js", "x")
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "x")
        r = self.sdlc("check-pr", "--base", "main", "--json", check=False)
        self.assertEqual(r.returncode, 1)
        res = {x["check"]: x["status"] for x in json.loads(r.stdout.strip().splitlines()[-1])["results"]}
        self.assertEqual(res["Acceptance criteria"], "fail")
        self.assertEqual(res["Scope"], "fail")
        self.assertEqual(res["Tests"], "fail")
        self.assertEqual(res["Test cases"], "fail")

    def test_reads_the_pr_body_when_sdlc_is_not_in_the_repo(self):
        shutil.rmtree(os.path.join(self.dir, ".sdlc"))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "no tracker here")
        self.git("checkout", "-q", "-b", "feature/SHOP-7-totals")
        self.write("src/a.js", "x")
        self.write("test/a.test.js", "x")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "feat: SHOP-7 totals")
        body = os.path.join(self.dir, "body.md")
        with open(body, "w") as f:
            f.write("## Ticket\n[SHOP-7]() - Totals\n\n## Acceptance criteria\n- [x] AC1: total shown\n\n"
                    "## Scope\n- `src/**`\n- `test/**`\n\n## Test cases\n"
                    "| ID | Criterion | Type | Steps | Expected result | Automated test |\n| --- | --- | --- | --- | --- | --- |\n"
                    "| TC1 | AC1 | positive | open cart | total shown | S1 |\n| TC2 | AC1 | edge | empty cart | total 0 | S2 |\n"
                    "\n## Risk & impact\n- low\n")
        r = self.sdlc("check-pr", "--base", "main", "--pr-body-file", body, env={"CLAUDE_PROJECT_DIR": ""})
        self.assertIn("SHOP-7", r.stdout)
        self.assertIn("| Scope | pass |", r.stdout)
        self.assertIn("| Test cases | pass | 2 test cases (1 positive, 1 edge) |", r.stdout)


class TestCiAndAgent(Base):
    def test_ci_install_vendors_the_checker(self):
        self.sdlc("init")
        self.sdlc("ci", "install")
        yml = self.read(".github/workflows/sdlc-pr.yml")
        self.assertIn("check-pr --base", yml)
        self.assertIn("anthropics/claude-code-action@v1", yml)
        self.assertIn("${{ github.base_ref }}", yml)
        self.assertTrue(os.path.exists(os.path.join(self.dir, ".github/sdlc/neutral.py")))
        r = subprocess.run([sys.executable, ".github/sdlc/sdlc.py", "check-pr", "--base", "HEAD"], cwd=self.dir,
                           env=self.env, capture_output=True, text=True)
        self.assertIn("sdlc PR check", r.stdout, r.stderr)      # the vendored copy runs without the plugin
        self.sdlc("ci", "install", "--review", "none", "--force")
        self.assertNotIn("claude-code-action", self.read(".github/workflows/sdlc-pr.yml"))

    def test_events_record_the_tool(self):
        self.sdlc("init")
        self.sdlc("new", "Thing", env={"SDLC_AGENT": "Codex"})
        events = [json.loads(l) for l in self.read(".sdlc/changelog/REQ-001.jsonl").splitlines()]
        self.assertEqual(events[0]["agent"], "codex")


if __name__ == "__main__":
    unittest.main()
