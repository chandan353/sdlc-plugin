"""Agent Skills for Codex, Antigravity and Cursor, and gate approvals from a terminal.
Run: python3 -m unittest discover -s tests"""
import json
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDLC = os.path.join(PLUGIN, "core", "sdlc.py")
PM = os.path.join(PLUGIN, "pm", "core", "pm_cli.py")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_workflow import Repo  # noqa: E402

CLAUDE_ONLY = re.compile(r"AskUserQuestion|\$ARGUMENTS|argument-hint|\$\{CLAUDE_PLUGIN_ROOT\}|/sdlc:|/pm:|"
                         r"(?<![\w.`/])/sdlc\b(?![./\w])|blocked by (the )?hooks|[Aa] hook (denies|blocks)")


def frontmatter(text):
    m = re.match(r"^---\nname: (.+)\ndescription: (.+)\n---\n", text)
    return (m.group(1), json.loads(m.group(2))) if m else (None, None)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sdlc-portable-")
        self.home = os.path.join(self.tmp, "home")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.home)
        os.makedirs(self.repo)
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=self.repo, check=True)
        self.env = {**{k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "SDLC_AGENT")},
                    "HOME": self.home, "CLAUDE_PROJECT_DIR": self.repo, "PATH": os.environ.get("PATH", "")}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, script, *args, check=True):
        r = subprocess.run([sys.executable, script, *args], cwd=self.repo, env=self.env, capture_output=True, text=True)
        if check and r.returncode != 0:
            raise AssertionError(f"{args} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def skills(self, folder):
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []


class TestExport(Base):
    def export(self, script, sub):
        out = os.path.join(self.tmp, sub)
        self.run_cli(script, "skills", "export", out)
        return out

    def check_folder(self, out):
        for name in self.skills(out):
            with open(os.path.join(out, name, "SKILL.md")) as f:
                text = f.read()
            got, desc = frontmatter(text)
            self.assertEqual(got, name, "name must match the folder (Cursor and the Agent Skills spec)")
            self.assertTrue(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name), name)
            self.assertTrue(0 < len(desc) <= 1024, name)
            self.assertIsNone(CLAUDE_ONLY.search(text), f"{name}: {CLAUDE_ONLY.search(text)}")

    def test_sdlc_skills_cover_skills_agents_and_commands(self):
        out = self.export(SDLC, "sdlc")
        names = self.skills(out)
        src = [n for n in os.listdir(os.path.join(PLUGIN, "skills"))]
        for n in src:
            self.assertIn("sdlc" if n == "sdlc" else f"sdlc-{n}", names)
        for n in ("sdlc-requirement-analyst", "sdlc-requirement-verifier", "sdlc-pick", "sdlc-dashboard",
                  "sdlc-setup-project"):
            self.assertIn(n, names)
        self.assertFalse([n for n in names if n.startswith("pm")], "SDLC and PM stay separate")
        self.check_folder(out)

    def test_pm_skills_are_separate_and_prefixed(self):
        out = self.export(PM, "pm")
        names = self.skills(out)
        self.assertEqual(names, sorted(f"pm-{n}" for n in os.listdir(os.path.join(PLUGIN, "pm", "skills"))))
        self.check_folder(out)
        with open(os.path.join(out, "pm-manager", "SKILL.md")) as f:
            text = f.read()
        self.assertIn("pm-team skill", text)
        self.assertIn("Outside Claude Code", text)

    def test_entry_skill_explains_the_rules_hooks_enforce_in_claude(self):
        with open(os.path.join(self.export(SDLC, "sdlc"), "sdlc", "SKILL.md")) as f:
            text = f.read()
        for s in ("sdlc workflow card", "sdlc workflow approve", "Never run that command yourself",
                  "sdlc-verification", "sdlc hooks install"):
            self.assertIn(s, text)

    def test_every_step_card_skill_and_agent_exists(self):
        names = set(self.skills(self.export(SDLC, "sdlc")))
        wfdir = os.path.join(PLUGIN, "core", "workflows")
        for f in os.listdir(wfdir):
            with open(os.path.join(wfdir, f)) as fh:
                wf = json.load(fh)
            for step in wf["steps"]:
                for s in step.get("skills", []) + step.get("agents", []):
                    self.assertIn(f"sdlc-{s}", names, f"{f}:{step['id']}")


class TestInstall(Base):
    def test_user_scope_puts_skills_where_each_tool_reads_them(self):
        self.run_cli(SDLC, "skills", "install")
        agents = os.path.join(self.home, ".agents", "skills")              # Codex and Cursor
        gemini = os.path.join(self.home, ".gemini", "config", "skills")    # Antigravity
        self.assertIn("sdlc", self.skills(agents))
        self.assertIn("sdlc", self.skills(gemini))
        with open(os.path.join(agents, "sdlc", "SKILL.md")) as f:
            self.assertIn(os.path.join(PLUGIN, "core", "sdlc.py"), f.read())
        launcher = os.path.join(self.home, ".local", "bin", "sdlc")
        self.assertTrue(os.access(launcher, os.X_OK))
        r = subprocess.run([launcher, "workflow", "list"], cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("feature", r.stdout)

    def test_gemini_cli_uses_the_agents_folder(self):
        self.run_cli(SDLC, "skills", "install", "--tool", "gemini", "--no-bin")
        self.assertIn("sdlc", self.skills(os.path.join(self.home, ".agents", "skills")))
        self.assertEqual(self.skills(os.path.join(self.home, ".gemini", "config", "skills")), [])

    def test_one_tool_only(self):
        self.run_cli(SDLC, "skills", "install", "--tool", "antigravity", "--no-bin")
        self.assertEqual(self.skills(os.path.join(self.home, ".agents", "skills")), [])
        self.assertIn("sdlc-pick", self.skills(os.path.join(self.home, ".gemini", "config", "skills")))
        self.assertFalse(os.path.exists(os.path.join(self.home, ".local", "bin", "sdlc")))

    def test_project_scope_names_no_local_path(self):
        self.run_cli(SDLC, "skills", "install", "--scope", "project")
        folder = os.path.join(self.repo, ".agents", "skills")
        self.assertIn("sdlc", self.skills(folder))
        for n in self.skills(folder):
            with open(os.path.join(folder, n, "SKILL.md")) as f:
                self.assertNotIn(PLUGIN, f.read())
        self.assertFalse(os.path.exists(os.path.join(self.home, ".local", "bin", "sdlc")))

    def test_uninstall_and_reinstall_touch_only_our_skills(self):
        foreign = os.path.join(self.home, ".agents", "skills", "verification")
        os.makedirs(foreign)
        with open(os.path.join(foreign, "SKILL.md"), "w") as f:
            f.write("---\nname: verification\ndescription: someone else's\n---\n")
        self.run_cli(SDLC, "skills", "install", "--no-bin")
        self.run_cli(PM, "skills", "install", "--no-bin")
        folder = os.path.join(self.home, ".agents", "skills")
        self.assertIn("pm-daily", self.skills(folder))
        self.run_cli(SDLC, "skills", "install", "--no-bin")            # again: replaces, doesn't duplicate
        n = len([x for x in self.skills(folder) if x.startswith("sdlc")])
        self.assertIn(f"{n} sdlc skills", self.run_cli(SDLC, "skills", "status").stdout)
        self.assertEqual(n, len(os.listdir(os.path.join(PLUGIN, "skills"))) + 5)
        self.run_cli(SDLC, "skills", "uninstall")
        left = self.skills(folder)
        self.assertIn("verification", left)
        self.assertIn("pm-manager", left, "uninstalling SDLC keeps the PM skills")
        self.assertFalse([n for n in left if n.startswith("sdlc")])

    def test_launcher_never_overwrites_someone_elses_file(self):
        bin_dir = os.path.join(self.home, ".local", "bin")
        os.makedirs(bin_dir)
        with open(os.path.join(bin_dir, "sdlc"), "w") as f:
            f.write("#!/bin/sh\necho mine\n")
        out = self.run_cli(SDLC, "skills", "install", "--tool", "codex").stdout
        self.assertIn("left alone", out)
        with open(os.path.join(bin_dir, "sdlc")) as f:
            self.assertIn("mine", f.read())


class TestTerminalApproval(Repo):
    def setUp(self):
        super().setUp()
        self.sdlc("workflow", "start", "demo")
        self.make_req()

    def in_terminal(self, *args, answer):
        """Run sdlc in a pseudo terminal, as a person at their own terminal would, and type the answer."""
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(self.dir)
            os.execve(sys.executable, [sys.executable, SDLC, *args], self.env)
        out, sent = b"", False
        while True:
            try:
                r, _, _ = select.select([fd], [], [], 10)
                if not r:
                    break
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            out += chunk
            if not sent and b"anything else cancels" in out:
                os.write(fd, answer.encode() + b"\n")
                sent = True
        _, status = os.waitpid(pid, 0)
        return os.waitstatus_to_exitcode(status), out.decode(errors="replace")

    def test_without_a_terminal_nothing_is_recorded(self):
        r = self.sdlc("workflow", "approve", check=False)
        self.assertEqual(r.returncode, 4)
        self.assertIn("own terminal", r.stdout)
        self.assertFalse(self.state()["active"].get("approvals", {}).get("plan"))

    def test_person_approves_in_terminal_then_next_passes(self):
        code, out = self.in_terminal("workflow", "approve", "plan", answer="approve")
        self.assertEqual(code, 0, out)
        ap = self.state()["active"]["approvals"]["plan"]["plan"]
        self.assertTrue(ap["approved"])
        self.assertEqual(ap["via"], "terminal")
        self.assertEqual(self.sdlc("workflow", "next").returncode, 0)

    def test_anything_but_the_word_cancels(self):
        code, _ = self.in_terminal("workflow", "approve", answer="yes")
        self.assertEqual(code, 1)
        self.assertFalse(self.state()["active"].get("approvals", {}).get("plan"))

    def test_reject_is_recorded_and_blocks(self):
        code, _ = self.in_terminal("workflow", "approve", "--reject", "--reason", "too wide", answer="reject")
        self.assertEqual(code, 0)
        self.assertFalse(self.state()["active"]["approvals"]["plan"]["plan"]["approved"])
        self.assertEqual(self.sdlc("workflow", "next", check=False).returncode, 3)

    def test_claude_may_not_run_approve(self):
        out = self.hook("pre", {"tool_name": "Bash", "tool_input": {"command": "sdlc workflow approve plan"}})
        self.assertIn("Approvals come from the user", self.deny_reason(out))

    def test_card_tells_other_tools_how_to_approve(self):
        self.assertIn("sdlc workflow approve plan", self.sdlc("workflow", "card").stdout)


if __name__ == "__main__":
    unittest.main()
