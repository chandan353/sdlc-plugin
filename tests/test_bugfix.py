"""Bugfix workflow, requirement types, resuming started work (--from auto), autopilot gates, plan approval guard."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tc_helper import write_testcases  # noqa: E402

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDLC = os.path.join(PLUGIN, "core", "sdlc.py")


def read(p):
    with open(p) as f:
        return f.read()


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sdlc-bug-")
        self.env = {**os.environ, "CLAUDE_PROJECT_DIR": self.dir}
        for k in ("SDLC_WORKFLOWS_DIR", "SDLC_AUTOPILOT"):
            self.env.pop(k, None)
        self.git("init", "-q", "-b", "main")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init")
        self.sdlc("init")
        cfgp = os.path.join(self.dir, ".sdlc/config.json")
        cfg = json.loads(read(cfgp))
        cfg["test_command"] = "cat tests/* 2>/dev/null; test -f src/fixed"     # prints the test ids like a runner
        with open(cfgp, "w") as f:
            json.dump(cfg, f)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.dir, check=True, capture_output=True, text=True).stdout.strip()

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

    def edit_req(self, rid, fn):
        p = os.path.join(self.dir, f".sdlc/requirements/{rid}.md")
        text = fn(read(p))
        with open(p, "w") as f:
            f.write(text)

    def write(self, rel, text=""):
        p = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def ready_req(self, rid="REQ-001", scope="src/orders/**"):
        self.edit_req(rid, lambda t: t.replace("- [ ] AC1: ...", "- [ ] AC1: total is correct")
                      .replace("- [ ] AC2: ...\n", "").replace("  - src/**\n  - tests/**", f"  - {scope}\n  - tests/**"))
        self.write(f".sdlc/scenarios/{rid}.feature", f"@{rid}\nFeature: x\n  @S1\n  Scenario: total\n    Given x\n")

    def status(self):
        return json.loads(self.sdlc("workflow", "status", "--json").stdout)


class TestRequirementTypes(Base):
    def test_bug_type_sets_branch_and_sections(self):
        self.sdlc("new", "Total is wrong", "--type", "bug")
        text = read(os.path.join(self.dir, ".sdlc/requirements/REQ-001.md"))
        self.assertIn("type: bug", text)
        self.assertIn("branch: fix/REQ-001-total-is-wrong", text)
        self.assertIn("## Reproduction", text)
        self.assertIn("## Root cause", text)

    def test_default_type_is_feature(self):
        self.sdlc("new", "Show total")
        text = read(os.path.join(self.dir, ".sdlc/requirements/REQ-001.md"))
        self.assertIn("branch: feature/REQ-001", text)
        self.assertNotIn("## Reproduction", text)


class TestBugfixWorkflow(Base):
    def test_run_to_fix(self):
        self.sdlc("workflow", "start", "bugfix")
        self.sdlc("new", "Total is wrong", "--type", "bug")
        self.ready_req()
        r = self.sdlc("workflow", "next", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("'Reproduction' is filled in", r.stdout)        # only the template comment so far
        self.edit_req("REQ-001", lambda t: t.replace("## Reproduction\n", "## Reproduction\nPOST /orders -> 500\n"))
        self.sdlc("workflow", "next")                                  # -> root-cause
        out = self.hook("pre", {"tool_name": "Write", "tool_input": {"file_path": f"{self.dir}/src/orders.js"}})
        self.assertIn("not part of this step", out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertEqual(self.sdlc("workflow", "next", check=False).returncode, 1)
        self.edit_req("REQ-001", lambda t: t.replace("## Root cause\n", "## Root cause\nsrc/orders.js:3 sums strings\n"))
        self.sdlc("workflow", "next")                                  # low risk: no gate -> testcases
        r = self.sdlc("workflow", "next", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("testcases new REQ-001", r.stdout)
        self.sdlc("testcases", "new", "REQ-001")
        self.assertEqual(self.sdlc("testcases", "check", "REQ-001", check=False).returncode, 1)   # still "..."
        write_testcases(self.dir, "REQ-001")
        self.sdlc("workflow", "next")                                  # -> failing-test
        self.sdlc("start", "REQ-001", "--branch")
        self.assertEqual(self.git("branch", "--show-current"), "fix/REQ-001-total-is-wrong")
        self.write("tests/test_total.py", "# REQ-001:S1\n")
        self.sdlc("workflow", "next")                                  # test fails (no src/fixed) -> fix
        self.assertEqual(self.sdlc("workflow", "next", check=False).returncode, 1)
        self.write("src/fixed")
        out = self.sdlc("workflow", "next").stdout                     # -> verify
        self.assertIn("step 6 of 8: Verify", out)

    def test_broken_runner_is_not_a_failing_test(self):
        self.sdlc("workflow", "start", "bugfix", "--ticket", "REQ-001", "--from", "failing-test")
        self.sdlc("new", "x", "--type", "bug")
        self.ready_req()
        self.sdlc("start", "REQ-001")
        self.write("tests/test_total.py", "# REQ-001:S1\n")
        cfgp = os.path.join(self.dir, ".sdlc/config.json")
        cfg = json.loads(read(cfgp))
        cfg["test_command"] = "echo 'Could not find tests/'; exit 1"
        with open(cfgp, "w") as f:
            json.dump(cfg, f)
        r = self.sdlc("workflow", "next", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("runner may be broken", r.stdout)

    def test_high_risk_fix_plan_needs_approval(self):
        self.sdlc("workflow", "start", "bugfix")
        self.sdlc("new", "Payment total wrong", "--type", "bug")
        self.ready_req(scope="src/payment.js")
        self.edit_req("REQ-001", lambda t: t.replace("## Reproduction\n", "## Reproduction\nx\n")
                      .replace("## Root cause\n", "## Root cause\nsrc/payment.js:1\n"))
        self.sdlc("workflow", "next")
        r = self.sdlc("workflow", "next", check=False)
        self.assertEqual(r.returncode, 3)
        self.assertIn("fix-plan", r.stdout)


class TestResumeAuto(Base):
    def test_started_requirement_resumes_at_build(self):
        self.sdlc("new", "Show total")
        self.ready_req()
        self.sdlc("start", "REQ-001")
        self.write("tests/test_total.py", "# REQ-001:S1\n")
        write_testcases(self.dir, "REQ-001")
        st = self.status()
        self.assertEqual(st["open_requirements"][0]["id"], "REQ-001")
        self.assertEqual(st["open_requirements"][0]["workflow"], "feature")
        out = self.sdlc("workflow", "start", "feature", "--ticket", "REQ-001", "--from", "auto").stdout
        self.assertIn("step 5 of 8 · Make the tests pass", out)
        self.assertEqual(self.status()["open_requirements"], [])

    def test_medium_risk_resumes_at_plan_for_approval(self):
        self.sdlc("new", "Route change")
        self.ready_req(scope="src/routes/**")
        self.sdlc("start", "REQ-001")
        out = self.sdlc("workflow", "start", "feature", "--ticket", "REQ-001", "--from", "auto").stdout
        self.assertIn("step 2 of 8", out)

    def test_bug_suggests_bugfix(self):
        self.sdlc("new", "Broken", "--type", "bug")
        self.assertEqual(self.status()["open_requirements"][0]["workflow"], "bugfix")

    def test_draft_without_criteria_starts_at_intake(self):
        self.sdlc("new", "Idea")
        out = self.sdlc("workflow", "start", "feature", "--ticket", "REQ-001", "--from", "auto").stdout
        self.assertIn("step 1 of 8", out)


class TestAutopilotGates(Base):
    def run_plan(self, scope):
        self.sdlc("workflow", "start", "feature")
        self.sdlc("new", "x")
        self.ready_req(scope=scope)
        self.sdlc("workflow", "next")
        return self.sdlc("workflow", "next", check=False)

    def test_medium_gate_asks_interactively_but_not_in_autopilot(self):
        self.assertEqual(self.run_plan("src/routes/**").returncode, 3)
        self.sdlc("workflow", "abort")
        shutil.rmtree(os.path.join(self.dir, ".sdlc/requirements"))
        self.env["SDLC_AUTOPILOT"] = "1"
        r = self.run_plan("src/routes/**")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_high_risk_still_needs_jira_approval_in_autopilot(self):
        self.env["SDLC_AUTOPILOT"] = "1"
        r = self.run_plan("src/payment.js")
        self.assertEqual(r.returncode, 3)
        self.assertIn("risk: high", r.stdout)


class TestPlanApprovalGuard(Base):
    def setUp(self):
        super().setUp()
        self.sdlc("new", "x")
        self.path = f"{self.dir}/.sdlc/requirements/REQ-001.md"

    def reason(self, tool, ti):
        out = self.hook("pre", {"tool_name": tool, "tool_input": ti, "cwd": self.dir})
        return out["hookSpecificOutput"]["permissionDecisionReason"] if isinstance(out, dict) else None

    def test_edit_to_true_denied(self):
        self.assertIn("comes from a human", self.reason("Edit", {"file_path": self.path, "old_string": "plan_approved: false",
                                                                  "new_string": "plan_approved: true"}))

    def test_bash_edit_denied_read_allowed(self):
        self.assertIn("comes from a human", self.reason("Bash", {"command": f"sed -i 's/plan_approved: false/plan_approved: true/' {self.path}"}))
        self.assertIsNone(self.reason("Bash", {"command": f"grep plan_approved {self.path}"}))

    def test_other_requirement_edits_allowed(self):
        self.assertIsNone(self.reason("Edit", {"file_path": self.path, "old_string": "## Context", "new_string": "## Context\nWhy"}))


class TestSkillsExist(unittest.TestCase):
    def test_every_skill_named_by_a_workflow_exists(self):
        skills = set(os.listdir(os.path.join(PLUGIN, "skills")))
        for p in os.listdir(os.path.join(PLUGIN, "core", "workflows")):
            d = json.loads(read(os.path.join(PLUGIN, "core", "workflows", p)))
            for s in d["steps"]:
                for sk in s.get("skills", []):
                    self.assertIn(sk, skills, (p, s["id"]))
                for ag in s.get("agents", []):
                    self.assertTrue(os.path.exists(os.path.join(PLUGIN, "agents", ag + ".md")), (p, ag))

    def test_skill_names_match_folders(self):
        for name in os.listdir(os.path.join(PLUGIN, "skills")):
            text = read(os.path.join(PLUGIN, "skills", name, "SKILL.md"))
            self.assertEqual(re.search(r"^name: (.+)$", text, re.M).group(1), name)


if __name__ == "__main__":
    unittest.main()
