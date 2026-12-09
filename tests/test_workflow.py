"""Workflow engine, step guards, gates, resume and token usage. Run: python3 -m unittest discover -s tests"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDLC = os.path.join(PLUGIN, "core", "sdlc.py")

TEST_WF = {
    "id": "demo", "title": "Demo", "menu": {"group": "new", "label": "Demo"},
    "steps": [
        {"id": "plan", "title": "Plan", "allowed": ["read", "edit:sdlc"],
         "exit": [{"check": "requirement_exists"}, {"check": "acs_min", "n": 1}],
         "gates": [{"id": "plan", "type": "human-approve", "what": "the plan"}]},
        {"id": "build", "title": "Build", "allowed": ["read", "edit:sdlc", "edit:scope", "edit:tests"],
         "exit": [{"check": "file_exists", "path": "src/done.txt"}]},
        {"id": "doc", "title": "Docs", "allowed": ["read", "edit:docs"],
         "exit": [{"check": "file_contains", "path": "README.md", "text": "done"}]},
    ],
}


class Repo(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sdlc-test-")
        self.wfdir = tempfile.mkdtemp(prefix="sdlc-wf-")
        with open(os.path.join(self.wfdir, "demo.json"), "w") as f:
            json.dump(TEST_WF, f)
        self.env = {**os.environ, "CLAUDE_PROJECT_DIR": self.dir, "SDLC_WORKFLOWS_DIR": self.wfdir}
        self.git("init", "-q", "-b", "main")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init")
        self.sdlc("init")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        shutil.rmtree(self.wfdir, ignore_errors=True)

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.dir, check=True, capture_output=True)

    def sdlc(self, *args, check=True):
        r = subprocess.run([sys.executable, SDLC, *args], cwd=self.dir, env=self.env, capture_output=True, text=True)
        if check and r.returncode != 0:
            raise AssertionError(f"sdlc {args} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def hook(self, kind, data):
        r = subprocess.run([sys.executable, SDLC, "hook", kind], cwd=self.dir, env=self.env, input=json.dumps(data),
                           capture_output=True, text=True)
        out = r.stdout.strip()
        try:
            return json.loads(out) if out.startswith("{") else out
        except json.JSONDecodeError:
            return out

    def write(self, rel, text):
        p = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def state(self):
        with open(os.path.join(self.dir, ".sdlc", "state.json")) as f:
            return json.load(f)

    def make_req(self):
        self.sdlc("new", "Email login", "--scope", "src/**")
        p = os.path.join(self.dir, ".sdlc/requirements/REQ-001.md")
        with open(p) as f:
            text = f.read().replace("- [ ] AC1: ...", "- [ ] AC1: user can log in").replace("- [ ] AC2: ...\n", "")
        with open(p, "w") as f:
            f.write(text)

    def approve(self, gate="plan", answer="Approve"):
        q = f"Approve the plan? [gate:{gate}]"
        return self.hook("post", {"tool_name": "AskUserQuestion", "tool_input": {"questions": [{"question": q}]},
                                  "tool_response": {"answers": {q: answer}}})

    def deny_reason(self, out):
        return out["hookSpecificOutput"]["permissionDecisionReason"] if isinstance(out, dict) else None


class TestTransitions(Repo):
    def test_start_prints_card_and_creates_state(self):
        out = self.sdlc("workflow", "start", "demo").stdout
        self.assertIn("DEMO · step 1 of 3 · Plan", out)
        self.assertIn("[gate:plan]", out)
        self.assertEqual(self.state()["active"]["step"], 0)

    def test_cannot_start_twice(self):
        self.sdlc("workflow", "start", "demo")
        r = self.sdlc("workflow", "start", "demo", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("already running", r.stderr)

    def test_next_refuses_until_exit_checks_pass(self):
        self.sdlc("workflow", "start", "demo")
        r = self.sdlc("workflow", "next", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("[NO] a requirement exists", r.stdout)

    def test_new_requirement_attaches_to_workflow(self):
        self.sdlc("workflow", "start", "demo")
        self.make_req()
        self.assertEqual(self.state()["active"]["req"], "REQ-001")

    def test_full_run_to_completion(self):
        self.sdlc("workflow", "start", "demo")
        self.make_req()
        self.approve()
        self.assertEqual(self.sdlc("workflow", "next").returncode, 0)
        self.write("src/done.txt", "x")
        self.sdlc("workflow", "next")
        self.write("README.md", "done")
        out = self.sdlc("workflow", "next").stdout
        self.assertIn("Demo complete", out)
        st = self.state()
        self.assertIsNone(st["active"])
        self.assertEqual(st["finished"][-1]["outcome"], "completed")
        self.assertEqual([h["step"] for h in st["finished"][-1]["history"]], ["plan", "build", "doc"])

    def test_abort(self):
        self.sdlc("workflow", "start", "demo")
        self.assertIn("Aborted", self.sdlc("workflow", "abort", "--reason", "changed mind").stdout)
        self.assertEqual(self.state()["finished"][-1]["outcome"], "aborted")


class TestGates(Repo):
    def setUp(self):
        super().setUp()
        self.sdlc("workflow", "start", "demo")
        self.make_req()

    def test_pending_human_gate_exits_3(self):
        r = self.sdlc("workflow", "next", check=False)
        self.assertEqual(r.returncode, 3)
        self.assertIn("waiting for the user's approval", r.stdout)

    def test_gate_answer_recorded_from_ask_user_question(self):
        out = self.approve()
        self.assertIn("Recorded", out["hookSpecificOutput"]["additionalContext"])
        ap = self.state()["active"]["approvals"]["plan"]["plan"]
        self.assertTrue(ap["approved"])
        self.assertEqual(ap["by"], "user")

    def test_change_request_is_not_approval(self):
        self.approve(answer="Change something: narrow the scope")
        r = self.sdlc("workflow", "next", check=False)
        self.assertEqual(r.returncode, 3)
        self.assertIn("narrow the scope", r.stdout)

    def test_question_without_token_is_ignored(self):
        q = "Approve the plan?"
        self.hook("post", {"tool_name": "AskUserQuestion", "tool_input": {"questions": [{"question": q}]},
                           "tool_response": {"answers": {q: "Approve"}}})
        self.assertEqual(self.sdlc("workflow", "next", check=False).returncode, 3)

    def test_model_cannot_prefill_gate_answers(self):
        q = "Approve the plan? [gate:plan]"
        out = self.hook("pre", {"tool_name": "AskUserQuestion",
                                "tool_input": {"questions": [{"question": q}], "answers": {q: "Approve"}}})
        self.assertIn("must be answered by the user", self.deny_reason(out))
        self.assertIsNone(self.deny_reason(self.hook("pre", {"tool_name": "AskUserQuestion",
                                                             "tool_input": {"questions": [{"question": q}]}})))

    def test_claude_cannot_write_state(self):
        for data in ({"tool_name": "Write", "tool_input": {"file_path": f"{self.dir}/.sdlc/state.json"}},
                     {"tool_name": "Edit", "tool_input": {"file_path": f"{self.dir}/.sdlc/state.json"}},
                     {"tool_name": "Bash", "tool_input": {"command": "echo '{}' > .sdlc/state.json"}}):
            self.assertIn("only through the engine", self.deny_reason(self.hook("pre", data)) or "", data)
        self.assertIsNone(self.deny_reason(self.hook("pre", {"tool_name": "Bash",
                                                             "tool_input": {"command": "cat .sdlc/state.json"}})))


class TestStepGuards(Repo):
    def setUp(self):
        super().setUp()
        self.sdlc("workflow", "start", "demo")
        self.make_req()

    def test_plan_step_blocks_source_edits(self):
        out = self.hook("pre", {"tool_name": "Write", "tool_input": {"file_path": f"{self.dir}/src/a.js"}})
        self.assertIn("Demo, step 1 of 3: Plan", self.deny_reason(out))

    def test_plan_step_allows_sdlc_edits(self):
        out = self.hook("pre", {"tool_name": "Edit", "tool_input": {"file_path": f"{self.dir}/.sdlc/requirements/REQ-001.md"}})
        self.assertIsNone(self.deny_reason(out))

    def test_plan_step_blocks_commit(self):
        out = self.hook("pre", {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}})
        self.assertIn("committing is not part of this step", self.deny_reason(out))

    def test_build_step_allows_scope_and_v1_scope_guard_still_applies(self):
        self.approve()
        self.sdlc("workflow", "next")
        self.sdlc("start", "REQ-001")
        self.assertIsNone(self.deny_reason(self.hook("pre", {"tool_name": "Write",
                                                             "tool_input": {"file_path": f"{self.dir}/src/a.js"}})))
        out = self.hook("pre", {"tool_name": "Write", "tool_input": {"file_path": f"{self.dir}/lib/b.js"}})
        self.assertIsNotNone(self.deny_reason(out))

    def test_reads_always_allowed(self):
        out = self.hook("pre", {"tool_name": "Read", "tool_input": {"file_path": f"{self.dir}/src/a.js"}})
        self.assertIsNone(self.deny_reason(out))


class TestResumeAndContext(Repo):
    def test_session_start_and_prompt_carry_the_card(self):
        self.sdlc("workflow", "start", "demo")
        session = self.hook("session", {"source": "resume"})
        self.assertIn("Active SDLC workflow (resume here)", session)
        self.assertIn("DEMO · step 1 of 3", session)
        prompt = self.hook("prompt", {"prompt": "hi"})
        self.assertIn("Start every reply with \"Demo, step 1 of 3: Plan\"", prompt)

    def test_no_workflow_no_prompt_noise(self):
        self.assertEqual(self.hook("prompt", {"prompt": "hi"}), "")

    def test_state_survives_new_process(self):
        self.sdlc("workflow", "start", "demo")
        self.make_req()
        self.approve()
        self.sdlc("workflow", "next")
        out = self.sdlc("workflow", "resume").stdout
        self.assertIn("step 2 of 3 · Build", out)

    def test_stop_blocks_once_when_step_unfinished_after_edits(self):
        self.sdlc("workflow", "start", "demo")
        self.hook("post", {"session_id": "s1", "tool_name": "Write",
                           "tool_input": {"file_path": f"{self.dir}/.sdlc/notes.md", "content": "x"}})
        out = self.hook("stop", {"session_id": "s1"})
        self.assertEqual(out["decision"], "block")
        self.assertIn("is not finished", out["reason"])
        self.assertEqual(self.hook("stop", {"session_id": "s1", "stop_hook_active": True}), "")

    def test_unset_repo_is_inert_except_env(self):
        shutil.rmtree(os.path.join(self.dir, ".sdlc"))
        self.assertIsNone(self.deny_reason(self.hook("pre", {"tool_name": "Write",
                                                             "tool_input": {"file_path": f"{self.dir}/src/a.js"}})))
        self.assertIsNotNone(self.deny_reason(self.hook("pre", {"tool_name": "Read",
                                                                "tool_input": {"file_path": f"{self.dir}/.env"}})))
        st = json.loads(self.sdlc("workflow", "status", "--json").stdout)
        self.assertFalse(st["set_up"])


class TestUsage(Repo):
    def transcript(self, entries):
        p = os.path.join(self.dir, "t.jsonl")
        with open(p, "a") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")
        return p

    @staticmethod
    def msg(mid, model, inp, out, cr=0):
        return {"type": "assistant", "message": {"id": mid, "model": model, "usage": {
            "input_tokens": inp, "output_tokens": out, "cache_creation_input_tokens": 0, "cache_read_input_tokens": cr}}}

    def test_usage_tagged_with_step_and_deduplicated(self):
        self.sdlc("workflow", "start", "demo")
        self.make_req()
        p = self.transcript([self.msg("m1", "claude-x", 10, 5), self.msg("m1", "claude-x", 10, 7),
                             {"type": "user", "message": {"content": "hi"}}, self.msg("m2", "claude-x", 3, 2, 100)])
        self.hook("stop", {"session_id": "s1", "transcript_path": p, "stop_hook_active": True})
        self.hook("stop", {"session_id": "s1", "transcript_path": p, "stop_hook_active": True})   # nothing new
        rows = json.loads(self.sdlc("usage", "REQ-001", "--json").stdout)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["step"], "plan")
        self.assertEqual(rows[0]["output_tokens"], 9)          # m1 counted once with its final usage, plus m2
        self.assertEqual(rows[0]["cache_read_input_tokens"], 100)
        self.transcript([self.msg("m3", "claude-x", 1, 1)])
        self.hook("stop", {"session_id": "s1", "transcript_path": p, "stop_hook_active": True})
        rows = json.loads(self.sdlc("usage", "REQ-001", "--json").stdout)
        self.assertEqual(rows[0]["output_tokens"], 10)

    def test_usage_closed_at_step_boundary(self):
        self.sdlc("workflow", "start", "demo")
        self.make_req()
        p = self.transcript([self.msg("m1", "claude-x", 1, 4)])
        self.hook("pre", {"session_id": "s1", "transcript_path": p, "tool_name": "Bash",
                          "tool_input": {"command": "sdlc workflow next"}})
        self.approve()
        self.sdlc("workflow", "next")
        self.transcript([self.msg("m2", "claude-x", 1, 6)])
        self.hook("stop", {"session_id": "s1", "transcript_path": p, "stop_hook_active": True})
        rows = {r["step"]: r["output_tokens"] for r in json.loads(self.sdlc("usage", "REQ-001", "--json").stdout)}
        self.assertEqual(rows, {"plan": 4, "build": 6})

    def test_pricing(self):
        with open(os.path.join(self.dir, ".sdlc/config.json")) as f:
            cfg = json.load(f)
        cfg["pricing"] = {"claude-x": {"input": 1_000_000, "output": 0}}
        with open(os.path.join(self.dir, ".sdlc/config.json"), "w") as f:
            json.dump(cfg, f)
        p = self.transcript([self.msg("m1", "claude-x", 2, 5)])
        self.hook("stop", {"session_id": "s1", "transcript_path": p, "stop_hook_active": True})
        rows = json.loads(self.sdlc("usage", "--by", "model", "--json").stdout)
        self.assertAlmostEqual(rows[0]["cost_usd"], 2.0)


class TestReview(Repo):
    REVIEW_WF = {"id": "rv", "title": "Rv", "menu": {"group": "new", "label": "Rv"},
                 "steps": [{"id": "review", "title": "Review", "allowed": ["read", "edit:sdlc"],
                            "exit": [{"check": "review_recorded"}]}]}

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.wfdir, "rv.json"), "w") as f:
            json.dump(self.REVIEW_WF, f)
        self.make_req()
        self.sdlc("workflow", "start", "rv", "--ticket", "REQ-001")

    def test_open_important_findings_block_the_step(self):
        r = self.sdlc("workflow", "next", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("nothing recorded", r.stdout)
        out = self.sdlc("review", "record", "REQ-001", "--found", "4", "--important", "2", "--fixed", "1").stdout
        self.assertIn("1 important still open", out)
        r = self.sdlc("workflow", "next", check=False)
        self.assertIn("1 important finding(s) not fixed", r.stdout)
        self.sdlc("review", "record", "REQ-001", "--found", "4", "--important", "2", "--fixed", "2", "--rounds", "2",
                  "--tool", "code-review")
        self.assertIn("complete", self.sdlc("workflow", "next").stdout)
        rv = json.loads(self.sdlc("review", "show", "REQ-001", "--json").stdout)
        self.assertEqual((rv["fixed"], rv["rounds"], rv["tools"]), (2, 2, ["code-review"]))
        events = [json.loads(l) for l in open(os.path.join(self.dir, ".sdlc/changelog/REQ-001.jsonl"))]
        self.assertEqual([e["fixed"] for e in events if e.get("event") == "review_recorded"], [1, 2])
        failed = [e for e in events if e.get("event") == "step_check_failed"]
        self.assertEqual([e["attempt"] for e in failed], [1, 2])
        self.assertEqual(len(self.state()["finished"][-1]["failed_checks"]), 2)

    def test_context_lists_criteria_scenarios_and_test_cases(self):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from tc_helper import write_testcases
        write_testcases(self.dir, "REQ-001")
        out = self.sdlc("review", "context", "REQ-001").stdout
        self.assertIn("AC1: user can log in", out)
        self.assertIn("| TC2 | AC1 | negative |", out)
        self.assertIn("A gap is", out)

    def test_waive_needs_a_reason_and_passes(self):
        self.assertNotEqual(self.sdlc("review", "record", "REQ-001", check=False).returncode, 0)
        self.sdlc("review", "record", "REQ-001", "--waive", "no review tool in this IDE")
        self.assertIn("waived: no review tool", self.sdlc("workflow", "next").stdout)


class TestTelemetry(Repo):
    def events(self, rid="REQ-001"):
        with open(os.path.join(self.dir, f".sdlc/changelog/{rid}.jsonl")) as f:
            return [json.loads(l) for l in f]

    def test_prompt_length_only_and_plugin_version(self):
        self.sdlc("workflow", "start", "demo")
        self.make_req()
        self.hook("prompt", {"session_id": "s1", "prompt": "please narrow the scope"})
        e = [x for x in self.events() if x.get("event") == "prompt"][-1]
        self.assertEqual((e["chars"], e["step"], e["workflow"]), (23, "plan", "demo"))
        self.assertNotIn("narrow", json.dumps(e))
        with open(os.path.join(PLUGIN, ".claude-plugin", "plugin.json")) as f:
            self.assertEqual(e["plugin_version"], json.load(f)["version"])

    def test_gate_wait_is_measured(self):
        self.sdlc("workflow", "start", "demo")
        self.make_req()
        q = "Approve the plan? [gate:plan]"
        self.hook("pre", {"tool_name": "AskUserQuestion", "tool_input": {"questions": [{"question": q}]}})
        self.assertIn("plan", self.state()["active"]["gates_asked"]["plan"])
        self.approve()
        ap = self.state()["active"]["approvals"]["plan"]["plan"]
        self.assertIn("asked_at", ap)
        self.assertGreaterEqual(ap["wait_s"], 0)
        e = [x for x in self.events() if x.get("event") == "gate_answered"][-1]
        self.assertTrue(e["approved"])
        self.assertIn("wait_s", e)

    def test_claude_hook_denials_are_logged(self):
        self.sdlc("workflow", "start", "demo")
        self.make_req()
        self.hook("pre", {"tool_name": "Write", "tool_input": {"file_path": f"{self.dir}/src/a.js"}})
        e = [x for x in self.events() if x.get("event") == "guard_denied"][-1]
        self.assertEqual((e["source"], e["rule"]), ("claude-hook", "step_not_allowed"))

    def test_default_prices_longest_prefix_wins(self):
        sys.path.insert(0, os.path.join(PLUGIN, "core"))
        import usage
        e = {"model": "claude-opus-5-5", "input_tokens": 1_000_000, "output_tokens": 0,
             "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
        self.assertAlmostEqual(usage.cost(e, usage.price_table({})), 4.0)
        self.assertAlmostEqual(usage.cost({**e, "model": "claude-opus-5"}, usage.price_table({})), 5.0)
        self.assertAlmostEqual(usage.cost(e, usage.price_table({"pricing": {"claude-opus-5-5": {"input": 1}}})), 1.0)
        self.assertIsNone(usage.cost({**e, "model": "gpt-x"}, usage.price_table({})))


class TestFeatureDefinition(unittest.TestCase):
    def test_bundled_workflows_are_valid(self):
        sys.path.insert(0, os.path.join(PLUGIN, "core"))
        import workflow as wf
        for p in os.listdir(os.path.join(PLUGIN, "core", "workflows")):
            with open(os.path.join(PLUGIN, "core", "workflows", p)) as f:
                d = json.load(f)
            ids = [s["id"] for s in d["steps"]]
            self.assertEqual(len(ids), len(set(ids)), p)
            for s in d["steps"]:
                for c in s.get("exit", []):
                    self.assertIn(c["check"], wf.CHEAP_CHECKS | {"command", "sdlc"}, (p, s["id"]))
                for x in s.get("allowed", []):
                    self.assertIn(x, wf.ACTION_TEXT, (p, s["id"]))
                for g in s.get("gates", []):
                    self.assertIn(g["type"], ("human-approve", "risk-gate"), (p, s["id"]))


if __name__ == "__main__":
    unittest.main()
