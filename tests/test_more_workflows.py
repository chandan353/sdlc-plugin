"""Hotfix, refactor, spike, docs and release workflows and the commands behind them."""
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


def read(p):
    with open(p) as f:
        return f.read()


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sdlc-wf6-")
        self.env = {**os.environ, "CLAUDE_PROJECT_DIR": self.dir}
        for k in ("SDLC_WORKFLOWS_DIR", "SDLC_AUTOPILOT"):
            self.env.pop(k, None)
        self.git("init", "-q", "-b", "main")
        self.commit("init", allow_empty=True)
        self.sdlc("init")
        self.config(test_command="cat tests/* 2>/dev/null; true")
        self.commit("chore: sdlc")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.dir, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, msg, allow_empty=False):
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", msg,
                 *(["--allow-empty"] if allow_empty else []))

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

    def config(self, **kw):
        p = os.path.join(self.dir, ".sdlc/config.json")
        cfg = json.loads(read(p))
        cfg.update(kw)
        with open(p, "w") as f:
            json.dump(cfg, f)

    def write(self, rel, text=""):
        p = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def edit_req(self, rid, *pairs):
        p = os.path.join(self.dir, f".sdlc/requirements/{rid}.md")
        text = read(p)
        for a, b in pairs:
            self.assertIn(a, text)
            text = text.replace(a, b)
        with open(p, "w") as f:
            f.write(text)

    def approve(self, gate):
        q = f"Approve? [gate:{gate}]"
        self.hook("post", {"tool_name": "AskUserQuestion", "tool_input": {"questions": [{"question": q}]},
                           "tool_response": {"answers": {q: "Approve"}}})

    def deny(self, path):
        out = self.hook("pre", {"tool_name": "Write", "tool_input": {"file_path": os.path.join(self.dir, path)}})
        return out["hookSpecificOutput"]["permissionDecisionReason"] if isinstance(out, dict) else None


class TestHotfix(Base):
    def test_branches_from_primary_and_targets_it(self):
        self.git("switch", "-q", "-c", "develop")
        self.write("dev-only.txt")
        self.commit("feat: dev work")
        self.config(integration_branch="develop", test_command="true")
        self.sdlc("new", "Checkout down", "--type", "hotfix", "--scope", "src/**")
        self.sdlc("start", "REQ-001", "--branch")
        self.assertTrue(self.git("branch", "--show-current").startswith("hotfix/REQ-001"))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "dev-only.txt")))      # cut from main, not develop
        self.edit_req("REQ-001", ("- [ ] AC1: ...", "- [x] AC1: works"), ("- [ ] AC2: ...\n", ""))
        os.remove(os.path.join(self.dir, ".sdlc/scenarios/REQ-001.feature"))
        self.write("src/fix.txt")
        write_testcases(self.dir, "REQ-001")
        self.commit("fix: REQ-001 fix")
        out = self.sdlc("ship", "REQ-001", "--dry-run").stdout
        self.assertIn("open PR into main", out)

    def test_fix_plan_always_needs_the_user(self):
        self.sdlc("workflow", "start", "hotfix")
        self.sdlc("new", "Down", "--type", "hotfix", "--scope", "src/orders/**")
        self.edit_req("REQ-001", ("- [ ] AC1: ...", "- [ ] AC1: works"),
                      ("## Reproduction\n", "## Reproduction\nx\n"), ("## Root cause\n", "## Root cause\na.js:1\n"))
        self.assertEqual(self.sdlc("workflow", "next", check=False).returncode, 3)
        self.approve("fix-plan")
        self.assertIn("step 2 of 6", self.sdlc("workflow", "next").stdout)


class TestUI(Base):
    def test_design_and_screenshots_need_the_user(self):
        self.assertIn("ui           extras   8 steps  UI change", self.sdlc("workflow", "list").stdout)
        self.sdlc("workflow", "start", "ui")
        self.sdlc("new", "Order list screen", "--scope", "src/**")
        self.edit_req("REQ-001", ("- [ ] AC1: ...", "- [ ] AC1: shows orders"), ("- [ ] AC2: ...\n", ""))
        self.assertIn("step 2 of 8", self.sdlc("workflow", "next").stdout)
        self.write(".sdlc/scenarios/REQ-001.feature", "Feature: x\n  Scenario: S1 shows orders\n")
        r = self.sdlc("workflow", "next", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn(".sdlc/ui/REQ-001.md exists", r.stdout + r.stderr)
        self.write(".sdlc/ui/REQ-001.md", "# Order list\n")
        r = self.sdlc("workflow", "next", check=False)
        self.assertEqual(r.returncode, 3)
        self.assertIn("design", r.stdout + r.stderr)                                   # waits for the screen plan OK
        self.approve("design")
        self.assertIn("step 3 of 8", self.sdlc("workflow", "next").stdout)
        self.sdlc("workflow", "abort")
        self.sdlc("workflow", "start", "ui", "--from", "look", "--ticket", "REQ-001")
        r = self.sdlc("workflow", "next", check=False)
        self.assertIn("at least 1 file(s) match .sdlc/ui/REQ-001/*.png (found 0)", r.stdout + r.stderr)
        self.write(".sdlc/ui/REQ-001/orders-default-390.png", "png")
        self.approve("screens")
        self.assertIn("step 7 of 8", self.sdlc("workflow", "next").stdout)



class TestDashboard(Base):
    def test_page_shows_requirements_workflow_and_tokens(self):
        self.sdlc("new", "Order list screen", "--scope", "src/**")
        self.sdlc("workflow", "start", "ui", "--ticket", "REQ-001")
        os.makedirs(os.path.join(self.dir, ".sdlc/usage"), exist_ok=True)
        self.write(".sdlc/usage/a.jsonl", json.dumps({"timestamp": "2026-10-22T07:00:00+00:00", "req": "REQ-001",
                   "workflow": "ui", "step": "intake", "model": "m", "input_tokens": 1000, "output_tokens": 500,
                   "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "total_tokens": 1500}) + "\n")
        out = self.sdlc("dashboard").stdout
        page = read(os.path.join(self.dir, ".sdlc/dashboard.html"))
        self.assertIn(".sdlc/dashboard.html", out)
        self.assertIn("Order list screen", page)
        self.assertIn("UI change", page)
        self.assertIn("step current", page)
        self.assertIn("1.5k", page)
        self.assertIn(".sdlc/dashboard.html", read(os.path.join(self.dir, ".gitignore")))
        self.assertNotIn("<script src", page)                     # self-contained


class TestRefactor(Base):
    def test_tests_are_read_only_while_refactoring(self):
        self.sdlc("workflow", "start", "refactor", "--from", "refactor")
        self.sdlc("new", "Extract pricing", "--type", "refactor", "--scope", "src/**", "tests/**")
        self.sdlc("start", "REQ-001")
        self.assertIsNone(self.deny("src/pricing.js"))
        self.assertIn("not part of this step", self.deny("tests/pricing.test.js"))


class TestSpike(Base):
    def test_full_spike(self):
        self.sdlc("workflow", "start", "spike")
        out = self.sdlc("new", "Which queue?", "--type", "spike").stdout
        self.assertNotIn(".feature", out)
        self.assertIn("branch: spike/REQ-001", read(os.path.join(self.dir, ".sdlc/requirements/REQ-001.md")))
        self.edit_req("REQ-001", ("- [ ] AC1: ...", "- [ ] AC1: pick a queue"), ("- [ ] AC2: ...\n", ""))
        self.sdlc("workflow", "next")
        self.assertIn("not part of this step", self.deny("src/queue.js"))
        self.assertIsNone(self.deny(".sdlc/spikes/REQ-001/try.js"))
        self.write(".sdlc/spikes/REQ-001.md", "# Which queue?\n## Findings\nSQS fits.\n")
        self.sdlc("workflow", "next")
        self.write(".sdlc/spikes/REQ-001.md", "# Which queue?\n## Findings\nSQS fits.\n## Recommendation\nSQS.\n")
        self.sdlc("check", "REQ-001", "AC1")
        self.sdlc("workflow", "next")
        r = self.sdlc("workflow", "next", check=False)
        self.assertIn("[NO] gate findings: waiting for the user", r.stdout)
        self.approve("findings")
        self.sdlc("done", "REQ-001")
        self.assertIn("Spike complete", self.sdlc("workflow", "next").stdout)


class TestDocs(Base):
    def test_links_and_dates(self):
        self.sdlc("workflow", "start", "docs", "--from", "verify")
        self.sdlc("new", "Guide", "--type", "docs", "--scope", "docs/**")
        self.write("docs/guide.md", "# Guide\nLast verified: 2020-01-01\nSee [testing](testing.md) and [web](https://x.y).\n")
        r = self.sdlc("workflow", "next", check=False)
        self.assertIn("broken: docs/guide.md -> testing.md", r.stdout)
        self.assertIn("not re-dated", r.stdout)
        self.write("docs/testing.md", "# Testing\n")
        self.sdlc("docs", "touch", "docs/guide.md")
        r = self.sdlc("workflow", "next", check=False)
        self.assertNotIn("broken", r.stdout)
        self.assertNotIn("not re-dated", r.stdout)


class TestRelease(Base):
    def setUp(self):
        super().setUp()
        self.write("package.json", '{\n  "name": "shop",\n  "version": "1.2.3"\n}\n')
        self.commit("chore: package")
        self.git("tag", "v1.2.3")
        self.sdlc("new", "Order total")
        self.write("src/a.js")
        self.commit("feat(orders): REQ-001 order total")
        self.sdlc("new", "Bad rounding", "--type", "bug")
        self.write("src/b.js")
        self.commit("fix(orders): REQ-002 rounding")
        self.write("src/c.js")
        self.commit("chore: tidy")

    def test_collect_groups_and_suggests_minor(self):
        out = self.sdlc("release", "collect").stdout
        self.assertIn("current version 1.2.3, suggested 1.3.0 (minor)", out)
        self.assertIn("1 commit(s) have no requirement", out)
        notes = read(os.path.join(self.dir, ".sdlc/releases/next.md"))
        self.assertIn("### Features\n- Order total (REQ-001)", notes)
        self.assertIn("### Fixes\n- Bad rounding (REQ-002)", notes)
        self.assertNotIn("feat(orders)", notes)

    def test_breaking_change_is_major(self):
        self.write("src/d.js")
        self.commit("feat(api)!: REQ-001 new order format")
        self.assertIn("suggested 2.0.0 (major)", self.sdlc("release", "collect").stdout)

    def test_prepare_bumps_and_ships_with_workflow_approval(self):
        self.sdlc("workflow", "start", "release")
        self.sdlc("release", "collect")
        self.sdlc("workflow", "next")
        r = self.sdlc("release", "prepare", "1.3.0", check=False)
        self.assertIn("TODO", r.stderr)
        notes = os.path.join(self.dir, ".sdlc/releases/next.md")
        self.write(".sdlc/releases/next.md", read(notes).replace(
            "TODO: two or three sentences for readers: what this release changes for them.", "Totals fixed."))
        self.sdlc("workflow", "next")
        out = self.sdlc("release", "prepare", "1.3.0").stdout
        self.assertIn("Prepared v1.3.0 as REQ-003", out)
        self.assertEqual(json.loads(read(os.path.join(self.dir, "package.json")))["version"], "1.3.0")
        cl = read(os.path.join(self.dir, "CHANGELOG.md"))
        self.assertTrue(cl.startswith("# Changelog\n\n## v1.3.0"))
        self.assertTrue(self.git("branch", "--show-current").startswith("chore/REQ-003-release-v1-3-0"))
        self.commit("chore(release): REQ-003 v1.3.0")
        self.sdlc("workflow", "next")
        self.sdlc("check", "REQ-003", "AC1", "AC2")
        self.assertEqual(self.sdlc("workflow", "next", check=False).returncode, 3)
        r = self.sdlc("ship", "REQ-003", "--dry-run", check=False)
        self.assertIn("without plan approval", r.stdout)                 # package.json is high risk
        self.approve("release")
        self.sdlc("workflow", "next")
        r = self.sdlc("ship", "REQ-003", "--dry-run", check=False)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("open PR into main", r.stdout)


class TestMenu(unittest.TestCase):
    def test_each_menu_group_fits_one_question(self):
        groups = {}
        for p in os.listdir(os.path.join(PLUGIN, "core", "workflows")):
            d = json.loads(read(os.path.join(PLUGIN, "core", "workflows", p)))
            groups.setdefault(d["menu"]["group"], []).append(d["id"])
        self.assertEqual(sorted(groups), ["change", "extras", "new", "setup"])
        for g, ids in groups.items():
            if g != "extras":                 # the skill pages extras: 3 that fit + "Show the others"
                self.assertLessEqual(len(ids), 4, (g, ids))
        self.assertLessEqual(len(groups["extras"]), 7)
        self.assertEqual(groups["new"], ["feature"])
        self.assertEqual(sorted(groups["change"]), ["bugfix", "hotfix"])


if __name__ == "__main__":
    unittest.main()
