"""Setup and onboard workflows, project docs, per-repo standards and starting mid-workflow."""
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDLC = os.path.join(PLUGIN, "core", "sdlc.py")
DOCS = ("CLAUDE.md", ".sdlc/project.md", ".sdlc/architecture.md", ".sdlc/conventions.md", ".sdlc/testing.md",
        ".sdlc/glossary.md")


def read(p):
    with open(p) as f:
        return f.read()


def load(p):
    return json.loads(read(p))


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sdlc-setup-")
        self.env = {**os.environ, "CLAUDE_PROJECT_DIR": self.dir}
        self.env.pop("SDLC_WORKFLOWS_DIR", None)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.dir, check=True, capture_output=True,
                              text=True).stdout.strip()

    def init_repo(self, d=None):
        d = d or self.dir
        os.makedirs(d, exist_ok=True)
        self.git("init", "-q", "-b", "main", cwd=d)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init", cwd=d)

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

    def fill_docs(self, only=None):
        for name in only or DOCS:
            p = os.path.join(self.dir, name)
            with open(p) as f:
                text = re.sub(r"^(\s*(\|\s*)?)TODO\b.*$", r"\1Filled in.", f.read(), flags=re.M)
            with open(p, "w") as f:
                f.write(text)

    def step(self):
        with open(os.path.join(self.dir, ".sdlc/state.json")) as f:
            st = json.load(f)
        return st["active"] and st["active"]["step"]

    def approve(self, gate):
        q = f"Approve the setup? [gate:{gate}]"
        self.hook("post", {"tool_name": "AskUserQuestion", "tool_input": {"questions": [{"question": q}]},
                           "tool_response": {"answers": {q: "Approve"}}})


class TestDocs(Base):
    def setUp(self):
        super().setUp()
        self.init_repo()
        self.sdlc("init")

    def test_init_creates_docs_with_verified_date(self):
        out = self.sdlc("docs", "init").stdout
        today = dt.date.today().isoformat()
        for name in DOCS + (".sdlc/decisions/0000-template.md",):
            self.assertTrue(os.path.exists(os.path.join(self.dir, name)), name)
            if not name.startswith(".sdlc/decisions"):
                self.assertIn(f"Last verified: {today}", read(os.path.join(self.dir, name)), name)
        self.assertIn("CLAUDE.md", out)
        self.assertIn("Created: nothing", self.sdlc("docs", "init").stdout)

    def test_existing_claude_md_is_kept_and_linked(self):
        with open(os.path.join(self.dir, "CLAUDE.md"), "w") as f:
            f.write("# Mine\n\nKeep this.\n")
        self.sdlc("docs", "init")
        text = read(os.path.join(self.dir, "CLAUDE.md"))
        self.assertTrue(text.startswith("# Mine\n\nKeep this."))
        self.assertIn(".sdlc/project.md", text)

    def test_check_lists_todo_sections_until_filled(self):
        self.sdlc("docs", "init")
        r = self.sdlc("docs", "check", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("TODO in: Goal", r.stdout)
        self.fill_docs()
        self.assertEqual(self.sdlc("docs", "check", check=False).returncode, 0)

    def test_touch_updates_last_verified(self):
        self.sdlc("docs", "init")
        p = os.path.join(self.dir, ".sdlc/architecture.md")
        with open(p) as f:
            text = re.sub(r"Last verified: \S+", "Last verified: 2020-01-01", f.read())
        with open(p, "w") as f:
            f.write(text)
        self.sdlc("docs", "touch", "architecture.md")
        self.assertIn(f"Last verified: {dt.date.today().isoformat()}", read(p))


class TestSetupWorkflow(Base):
    def test_start_in_unset_repo_initialises(self):
        self.init_repo()
        out = self.sdlc("workflow", "start", "setup").stdout
        self.assertIn("SETUP · step 1 of 6 · Project layout", out)
        self.assertTrue(os.path.isdir(os.path.join(self.dir, ".sdlc")))

    def test_full_setup_run(self):
        self.init_repo()
        self.sdlc("workflow", "start", "setup")
        self.assertEqual(self.sdlc("workflow", "next", check=False).returncode, 1)      # docs not created yet
        self.sdlc("docs", "init")
        self.sdlc("workflow", "next")                                                    # layout -> interview
        r = self.sdlc("workflow", "next", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("'Goal' is filled in", r.stdout)
        self.fill_docs([".sdlc/project.md", ".sdlc/architecture.md"])
        self.sdlc("workflow", "next")                                                    # -> conventions
        self.fill_docs([".sdlc/conventions.md", ".sdlc/testing.md"])
        self.sdlc("workflow", "next")                                                    # -> standards
        self.assertEqual(self.sdlc("workflow", "next", check=False).returncode, 1)
        self.sdlc("setup", "--primary", "main", "--test-cmd", "true", "--state-tracking", "local")
        self.assertIn(".sdlc/state.json", read(os.path.join(self.dir, ".gitignore")))
        self.sdlc("workflow", "next")                                                    # -> review
        self.assertEqual(self.sdlc("workflow", "next", check=False).returncode, 1)       # CLAUDE.md, glossary TODO
        self.fill_docs()
        r = self.sdlc("workflow", "next", check=False)
        self.assertEqual(r.returncode, 3, r.stdout)                                      # always needs the user
        self.approve("setup")
        self.sdlc("workflow", "next")                                                    # -> commit
        r = self.sdlc("workflow", "next", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("uncommitted", r.stdout)
        deny = self.hook("pre", {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}, "cwd": self.dir})
        self.assertIn("protected branch", deny["hookSpecificOutput"]["permissionDecisionReason"])
        self.git("checkout", "-q", "-b", "chore/sdlc-setup")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "chore: set up SDLC kit")
        self.assertIn("Setup complete", self.sdlc("workflow", "next").stdout)

    def test_interview_step_does_not_block_stop(self):
        self.init_repo()
        self.sdlc("workflow", "start", "setup")
        self.sdlc("docs", "init")
        self.sdlc("workflow", "next")
        self.hook("post", {"tool_name": "Write", "session_id": "s1",
                           "tool_input": {"file_path": f"{self.dir}/.sdlc/project.md"}})
        self.assertEqual(self.hook("stop", {"session_id": "s1"}), "")

    def test_onboard_from_standards_skips_and_stop_hook_copes(self):
        self.init_repo()
        self.sdlc("init")
        out = self.sdlc("workflow", "start", "onboard", "--from", "standards").stdout
        self.assertIn("step 4 of 6", out)
        st = load(os.path.join(self.dir, ".sdlc/state.json"))
        self.assertEqual([h["step"] for h in st["active"]["history"]], ["layout", "analyze", "interview"])
        self.hook("post", {"tool_name": "Write", "session_id": "s1",
                           "tool_input": {"file_path": f"{self.dir}/.sdlc/config.json"}})
        out = self.hook("stop", {"session_id": "s1"})
        self.assertEqual(out["decision"], "block")
        self.assertIn("pull_request_template", out["reason"])

    def test_bad_from_step(self):
        self.init_repo()
        self.sdlc("init")
        r = self.sdlc("workflow", "start", "setup", "--from", "nope", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("has no step 'nope'", r.stderr)


class TestWorkspaceSetup(Base):
    def test_setup_repo_writes_into_that_repo(self):
        for n in ("api", "web"):
            self.init_repo(os.path.join(self.dir, n))
        self.sdlc("init")
        self.sdlc("setup", "--jira-project", "ABC", "--no-ci")
        out = self.sdlc("setup", "--repo", "api", "--primary", "develop", "--test-cmd", "pytest").stdout
        self.assertIn("Project standards for api", out)
        self.assertTrue(os.path.exists(os.path.join(self.dir, "api/.github/pull_request_template.md")))
        self.assertTrue(os.path.exists(os.path.join(self.dir, "api/docs/WORKFLOW.md")))
        cfg = load(os.path.join(self.dir, ".sdlc/config.json"))
        self.assertEqual(cfg["workspace"]["repos"]["api"]["primary_branch"], "develop")
        self.assertEqual(cfg["workspace"]["repos"]["api"]["test_command"], "pytest")
        self.assertEqual(cfg["jira"]["project_key"], "ABC")
        self.assertNotIn("test_command", {k: v for k, v in cfg.items() if v == "pytest"})
        r = self.sdlc("setup", "--repo", "nope", check=False)
        self.assertIn("unknown repo 'nope'", r.stderr)

    def test_standards_written_checks_every_repo(self):
        for n in ("api", "web"):
            self.init_repo(os.path.join(self.dir, n))
        self.sdlc("workflow", "start", "setup", "--from", "standards")
        self.sdlc("setup", "--repo", "api")
        r = self.sdlc("workflow", "next", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("web: .github/pull_request_template.md", r.stdout)
        self.sdlc("setup", "--repo", "web")
        self.sdlc("workflow", "next")


class TestFoundInLiveRun(Base):
    """Issues the end-to-end run turned up (docs/test-run.md)."""
    def test_generated_examples_use_the_project_key_and_real_checks(self):
        self.init_repo()
        self.sdlc("setup", "--primary", "main", "--test-cmd", "npm test", "--lint-cmd", "npm run lint", "--no-ci",
                  "--jira-project", "SHOP", "--jira-url", "https://shop.atlassian.net")
        wf = read(os.path.join(self.dir, "docs/WORKFLOW.md"))
        pr = read(os.path.join(self.dir, ".github/pull_request_template.md"))
        self.assertIn("SHOP-123", wf)
        self.assertNotIn("AS-123", wf + pr)
        self.assertNotIn("genesis", wf)
        self.assertIn("https://shop.atlassian.net/browse/SHOP-123", pr)
        self.assertIn("`npm run lint` passes", pr)
        self.assertNotIn("build` passes", pr)

    def test_claude_md_is_editable_in_doc_steps(self):
        self.init_repo()
        self.sdlc("workflow", "start", "setup", "--from", "interview")
        out = self.hook("pre", {"tool_name": "Edit", "tool_input": {"file_path": f"{self.dir}/CLAUDE.md"}})
        self.assertEqual(out, "")

    def test_finished_workflow_leaves_state_committed(self):
        self.init_repo()
        self.git("checkout", "-q", "-b", "chore/x")
        self.sdlc("workflow", "start", "setup", "--from", "commit")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "chore: setup")
        self.sdlc("workflow", "next")
        self.assertEqual(self.git("status", "--porcelain", "--", ".sdlc"), "")


class TestDocsCurrent(Base):
    def test_feature_verify_needs_touched_docs(self):
        self.init_repo()
        self.sdlc("init")
        self.sdlc("docs", "init")
        p = os.path.join(self.dir, ".sdlc/architecture.md")
        with open(p) as f:
            text = re.sub(r"Last verified: \S+", "Last verified: 2020-01-01", f.read())
        with open(p, "w") as f:
            f.write(text)
        cfgp = os.path.join(self.dir, ".sdlc/config.json")
        cfg = load(cfgp)
        cfg["docs_map"] = {"architecture.md": ["src/routes/**"]}
        with open(cfgp, "w") as f:
            json.dump(cfg, f)
        os.makedirs(os.path.join(self.dir, "src/routes"))
        open(os.path.join(self.dir, "src/routes/a.py"), "w").close()
        code = ("import sys; sys.argv=['sdlc']; sys.path.insert(0,%r); import sdlc, workflow as wf; "
                "print(wf.run_check(sdlc, {'started': '2099-01-01'}, {'check': 'docs_current'}))"
                % os.path.join(PLUGIN, "core"))
        run = lambda: subprocess.run([sys.executable, "-c", code], cwd=self.dir, env=self.env, capture_output=True,
                                     text=True).stdout
        self.assertIn("stale: architecture.md", run())
        code = code.replace("2099-01-01", dt.date.today().isoformat())
        self.sdlc("docs", "touch", "architecture.md")
        self.assertIn("(True", run())


if __name__ == "__main__":
    unittest.main()
