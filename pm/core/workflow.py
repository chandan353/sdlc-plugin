"""Workflow engine for the SDLC kit: workflow definitions (JSON), state in .sdlc/state.json, exit checks and gates.

IDE-neutral. `sdlc.py` passes itself in as `k` (the kit module) so this file can reuse its helpers
(ROOT, SDLC, config, get_req, active_req_id, scenario_coverage, risk_tier, ...).
"""
import datetime as dt
import fnmatch
import glob
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFS_DIR = os.environ.get("SDLC_WORKFLOWS_DIR") or os.path.join(HERE, "workflows")
GROUPS = {"setup": "Set up a project", "new": "Start something new", "change": "Change existing code",
          "extras": "More workflows"}
CHEAP_CHECKS = {"file_exists", "file_contains", "requirement_exists", "requirement_active", "acs_min", "scope_set",
                "all_acs_ticked", "scenarios_covered", "handoff_updated", "doc_verified", "doc_section_filled",
                "docs_filled", "docs_current", "standards_written", "committed", "md_links", "docs_dated", "files_min",
                "review_recorded", "testcases_written"}
GATE_TOKEN = "[gate:{id}]"


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


# ------------------------------------------------------------------ definitions

def load_defs():
    defs = {}
    for p in sorted(glob.glob(os.path.join(DEFS_DIR, "*.json"))):
        with open(p) as f:
            d = json.load(f)
        defs[d["id"]] = d
    return defs


def get_def(name):
    d = load_defs().get(name)
    if not d:
        raise KeyError(f"unknown workflow '{name}' (have: {', '.join(sorted(load_defs())) or 'none'})")
    return d


# ------------------------------------------------------------------------ state

def state_path(k):
    return os.path.join(k.SDLC, "state.json")


def load_state(k):
    st = k.read_json(state_path(k), {})
    st.setdefault("version", 2)
    st.setdefault("active", None)
    st.setdefault("finished", [])
    return st


def save_state(k, st):
    k.write_json(state_path(k), st)


def active(k):
    return load_state(k).get("active")


def current_step(k, st=None):
    """(definition, step dict, active state) or (None, None, None) when no workflow is running."""
    st = st or load_state(k)
    a = st.get("active")
    if not a:
        return None, None, None
    try:
        d = get_def(a["workflow"])
    except KeyError:
        return None, None, a
    return d, d["steps"][a["step"]], a


def req_id(k, a):
    if a and a.get("req"):
        return a["req"]
    return k.active_req_id()


def fill(k, a, text):
    cfg = k.config()
    rid = req_id(k, a) or "<REQ>"
    return (text.replace("{req}", rid).replace("{test_command}", cfg.get("test_command") or "")
            .replace("{lint_command}", cfg.get("lint_command") or "").replace("{build_command}", cfg.get("build_command") or ""))


# ------------------------------------------------------------------- step cards

ACTION_TEXT = {"read": "read anything", "edit:sdlc": "edit .sdlc/** and CLAUDE.md", "edit:tests": "edit tests",
               "edit:scope": "edit files in the requirement's scope", "edit:docs": "edit docs (*.md, docs/**)",
               "edit:any": "edit any file", "git:commit": "commit", "git:push": "push the work branch"}


def position(d, a):
    step = d["steps"][a["step"]]
    return f"{d['title']}, step {a['step'] + 1} of {len(d['steps'])}: {step['title']}"


def card(k, short=False):
    d, step, a = current_step(k)
    if not a:
        return ""
    if not d:
        return f"SDLC: active workflow '{a['workflow']}' has no definition any more. Run `{k.TOOL} workflow abort`."
    allowed = step.get("allowed", ["read"])
    gates = pending_gates(k, d, step, a)
    if short:
        lines = [f"SDLC workflow: {position(d, a)}.",
                 f"Skill(s): {', '.join(step.get('skills', [])) or '-'}. Allowed: "
                 f"{', '.join(ACTION_TEXT.get(x, x) for x in allowed)}.",
                 f"Start every reply with \"{position(d, a)}\". When the step is done, run `{k.TOOL} workflow next`."]
        gates = [g for g in gates if gate_applies(k, a, g)]
        if gates:
            lines.append("Needs the user's approval before `workflow next`: " + "; ".join(g.get("what", g["id"]) for g in gates))
        return "\n".join(lines)
    out = [f"{d['title'].upper()} · step {a['step'] + 1} of {len(d['steps'])} · {step['title']}"]
    rid = req_id(k, a)
    if rid:
        out.append(f"Requirement: {rid}")
    if step.get("skills"):
        out.append("Load skill(s): " + ", ".join(step["skills"]))
    if step.get("agents"):
        out.append("Use agent(s): " + ", ".join(step["agents"]))
    if step.get("do"):
        out.append("Do: " + fill(k, a, step["do"]))
    if step.get("questions"):
        out.append("Ask the user (a few at a time, with your tool's question options where they fit):")
        out += [f"  - {q}" for q in step["questions"]]
    if step.get("outputs"):
        out.append("Produce: " + "; ".join(fill(k, a, o) for o in step["outputs"]))
    out.append("Allowed: " + ", ".join(ACTION_TEXT.get(x, x) for x in allowed)
               + ". Anything else is blocked (Claude hooks, git hooks and the PR check).")
    if step.get("exit"):
        out.append("Done when: " + "; ".join(describe_check(k, a, c) for c in step["exit"]))
    for g in step.get("gates", []):
        if g["type"] == "human-approve" and (approval(a, step["id"], g["id"]) or {}).get("approved"):
            continue
        out.append(gate_instruction(g))
    nxt = f"`{k.TOOL} workflow next`"
    out.append(f"Then run {nxt}. It checks the exit criteria and gates and moves to the next step.")
    out.append(f"Start every reply with: \"{position(d, a)}\". Never edit .sdlc/state.json.")
    return "\n".join(out)


def gate_instruction(g):
    if g["type"] == "human-approve":
        token = GATE_TOKEN.format(id=g["id"])
        cond = ""
        if (g.get("when") or {}).get("risk"):
            cond = (f"Only when the risk tier is {'/'.join(g['when']['risk'])} (`sdlc risk <REQ>`); for any other tier "
                    "it passes automatically at `workflow next`, so don't ask. ")
        return (f"Gate (human approval): {cond}Show the user {g.get('what', 'the result')}, built from the real files and "
                f"command output, then ask with AskUserQuestion. The question text must contain {token}; offer the "
                f"options \"Approve\", \"Change something\" and \"Reject\". Only the user's answer counts. "
                f"In a tool without AskUserQuestion (Codex, Antigravity, Cursor), ask the user to run "
                f"`sdlc workflow approve {g['id']}` in their own terminal; never run it yourself.")
    if g["type"] == "risk-gate":
        return ("Gate (risk): `sdlc risk {req}` decides the tier. A tier that needs approval waits for a human "
                "approval in this step (or the Jira plan-approved label).")
    return f"Gate: {g['type']}"


def describe_check(k, a, c):
    t = c["check"]
    return {
        "file_exists": lambda: f"{fill(k, a, c['path'])} exists",
        "files_min": lambda: f"at least {c.get('n', 1)} file(s) match {fill(k, a, c['path'])}",
        "file_contains": lambda: f"{fill(k, a, c['path'])} contains {c.get('text') or c.get('regex')!r}",
        "command": lambda: (f"`{fill(k, a, c['run'])}` fails (tests are written before the code)" if c.get("expect_fail")
                            else f"`{fill(k, a, c['run'])}` succeeds") if fill(k, a, c["run"]).strip()
                            else "no command configured for this check (skipped)",
        "sdlc": lambda: f"`{k.TOOL} {fill(k, a, ' '.join(c['args']))}` succeeds",
        "requirement_exists": lambda: "a requirement exists for this work",
        "requirement_active": lambda: "the requirement is started (`sdlc start`)",
        "acs_min": lambda: f"at least {c.get('n', 1)} acceptance criteria",
        "scope_set": lambda: "scope: is filled in",
        "all_acs_ticked": lambda: "every acceptance criterion is ticked (verified)",
        "scenarios_covered": lambda: "every scenario has a test",
        "handoff_updated": lambda: "## Handoff is written",
        "doc_verified": lambda: f"{c['path']} has a current 'Last verified' date",
        "doc_section_filled": lambda: f"{fill(k, a, c['path'])} '{c['section']}' is filled in (no TODO)",
        "docs_filled": lambda: "CLAUDE.md and the .sdlc project docs have no TODO left",
        "docs_current": lambda: "docs affected by this change were re-verified (`sdlc docs touch <doc>`)",
        "standards_written": lambda: "`sdlc setup` has written the PR template and docs/WORKFLOW.md"
                                     + (" in every workspace repo" if k.workspace_repos(k.config()) else ""),
        "md_links": lambda: "relative links in the changed Markdown files point to files that exist",
        "docs_dated": lambda: "changed docs with a 'Last verified' line carry a date from this workflow run",
        "committed": lambda: f"{', '.join(c['paths'])} are committed (no uncommitted changes)",
        "testcases_written": lambda: "written test cases cover every acceptance criterion, with at least one negative "
                                     "or edge case (`sdlc testcases check`)",
        "review_recorded": lambda: "the PR review is recorded (`sdlc review record`), with every important finding "
                                   "fixed or the review waived with a reason",
    }.get(t, lambda: t)()


# ----------------------------------------------------------------------- checks

def run_check(k, a, c, cheap_only=False):
    """Return (ok, message). ok is None when the check was skipped (cheap_only)."""
    t = c["check"]
    if cheap_only and t not in CHEAP_CHECKS:
        return None, describe_check(k, a, c) + " (not run)"
    rid = req_id(k, a)
    req = k.get_req(rid) if rid else None
    desc = describe_check(k, a, c)
    try:
        if t == "file_exists":
            p = os.path.join(k.ROOT, fill(k, a, c["path"]))
            return bool(glob.glob(p)), desc
        if t == "files_min":
            hits = glob.glob(os.path.join(k.ROOT, fill(k, a, c["path"])), recursive=True)
            return len(hits) >= c.get("n", 1), desc + f" (found {len(hits)})"
        if t == "file_contains":
            p = os.path.join(k.ROOT, fill(k, a, c["path"]))
            text = open(p).read() if os.path.exists(p) else ""
            ok = (c["text"] in text) if "text" in c else bool(re.search(c["regex"], text, re.M))
            return ok, desc
        if t == "command" and c["run"] in ("{test_command}", "{lint_command}", "{build_command}") and k.workspace_repos(k.config()):
            key = c["run"].strip("{}")
            outs = []
            for r in k.req_repos(req, k.config()) if req else []:
                if not r[key]:
                    continue
                rr = subprocess.run(r[key], shell=True, cwd=r["abs"], capture_output=True, text=True, timeout=c.get("timeout", 900))
                ok1 = (rr.returncode != 0 and ran_tests_for(rid, rr.stdout + rr.stderr)) if c.get("expect_fail") \
                    else (rr.returncode == 0)
                outs.append((r["name"], ok1, (rr.stdout + rr.stderr).strip().splitlines()[-2:]))
            if not outs:
                return True, f"no {key.replace('_', ' ')} configured for the touched repos (skipped)"
            ok = any(o[1] for o in outs) if c.get("expect_fail") else all(o[1] for o in outs)
            return ok, f"{key.replace('_', ' ')} {'fails' if c.get('expect_fail') else 'passes'} in " + ", ".join(
                f"{n} [{'ok' if o else 'NO'}]" + ("" if o else " -- " + " | ".join(t)) for n, o, t in outs)
        if t in ("command", "sdlc"):
            if t == "command":
                cmd = fill(k, a, c["run"])
                if not cmd.strip():
                    return True, desc
                r = subprocess.run(cmd, shell=True, cwd=k.ROOT, capture_output=True, text=True, timeout=c.get("timeout", 900))
            else:
                args = [fill(k, a, x) for x in c["args"]]
                r = subprocess.run(["python3", os.path.join(HERE, "sdlc.py")] + args, cwd=k.ROOT,
                                   capture_output=True, text=True, timeout=c.get("timeout", 900),
                                   env={**os.environ, "CLAUDE_PROJECT_DIR": k.ROOT})
            ok = (r.returncode != 0) if c.get("expect_fail") else (r.returncode == 0)
            tail = (r.stdout + r.stderr).strip().splitlines()[-3:]
            if ok and c.get("expect_fail") and t == "command" and not ran_tests_for(rid, r.stdout + r.stderr):
                return False, desc + (f" -- it failed, but no test for {rid} shows in the output, so the runner may be "
                                      f"broken rather than the new tests failing. Make the runner work and the "
                                      f"{rid} tests fail by name. Output: " + " | ".join(tail))
            return ok, desc + ("" if ok else " -- " + " | ".join(tail))
        if t == "requirement_exists":
            return req is not None, desc + (f" ({rid})" if req else "")
        if t == "requirement_active":
            return bool(req and req.status == "active"), desc
        if t == "acs_min":
            n = len([x for x in (req.acs if req else []) if x["text"].strip(" .") not in ("", "...")])
            return n >= c.get("n", 1), desc + f" (has {n})"
        if t == "scope_set":
            return bool(req and req.scope and req.scope != ["src/**", "tests/**"]) or bool(req and c.get("allow_default") and req.scope), desc
        if t == "all_acs_ticked":
            return bool(req and req.acs and not req.open_acs), desc + (f" (open: {', '.join(x['id'] for x in req.open_acs)})" if req and req.open_acs else "")
        if t == "scenarios_covered":
            cov = k.scenario_coverage(rid) if rid else []
            missing = [s["id"] for s in cov if not s["tests"]]
            return bool(cov) and not missing, desc + (f" (missing: {', '.join(missing)})" if missing else "")
        if t == "handoff_updated":
            h = re.sub(r"<!--.*?-->", "", req.section("Handoff") if req else "", flags=re.S).strip()
            return bool(h), desc
        if t == "doc_section_filled":
            p = os.path.join(k.ROOT, fill(k, a, c["path"]))
            if not os.path.exists(p):
                return False, desc + " (file missing)"
            with open(p) as f:
                text = f.read()
            m = re.search(rf"^#{{2,}}\s+{re.escape(c['section'])}\s*\n(.*?)(?=^#{{1,}}\s|\Z)", text, re.M | re.S)
            body = re.sub(r"<!--.*?-->", "", m.group(1), flags=re.S).strip() if m else ""
            if not m:
                return False, desc + f" (add a '## {c['section']}' section)"
            return bool(body) and not re.search(r"^\s*(\|\s*)?TODO\b", body, re.M), desc
        if t == "docs_filled":
            left = []
            for name in ("CLAUDE.md",) + tuple(".sdlc/" + d for d in k.PROJECT_DOCS):
                p = os.path.join(k.ROOT, name)
                if not os.path.exists(p):
                    left.append(f"{name} missing")
                elif k.doc_todos(p):
                    left.append(f"{name}: {', '.join(k.doc_todos(p))}")
            return not left, desc + (f" (left: {'; '.join(left)})" if left else "")
        if t == "docs_current":
            cfg = k.config()
            since = (a.get("started") or "")[:10]
            files = k.changed_files(cfg)
            stale = []
            for doc, globs in (cfg.get("docs_map") or {}).items():
                hit = [f for f in files if k.gmatch(f, globs)]
                p = os.path.join(k.SDLC, doc) if not os.path.exists(os.path.join(k.ROOT, doc)) else os.path.join(k.ROOT, doc)
                if hit and (k.doc_verified(p) or "") < since:
                    stale.append(f"{doc} (changed: {', '.join(hit[:3])})")
            return not stale, desc + (f" -- stale: {'; '.join(stale)}" if stale else "")
        if t == "standards_written":
            repos = k.workspace_repos(k.config())
            dirs = [(r["name"], r["abs"]) for r in repos] or [(".", k.ROOT)]
            need = (".github/pull_request_template.md", "docs/WORKFLOW.md")
            miss = [f"{n}: {f}" for n, d in dirs for f in need if not os.path.exists(os.path.join(d, f))]
            return not miss, desc + (f" (missing {'; '.join(miss)})" if miss else "")
        if t in ("md_links", "docs_dated"):
            files = [f for f in k.changed_files(k.config()) if f.endswith(".md") and os.path.exists(os.path.join(k.ROOT, f))]
            since, bad = (a.get("started") or "")[:10], []
            for f in files:
                with open(os.path.join(k.ROOT, f)) as fh:
                    text = fh.read()
                if t == "md_links":
                    for target in re.findall(r"\]\(([^)\s]+)\)", text):
                        if re.match(r"^(https?:|mailto:|#)", target):
                            continue
                        path = os.path.normpath(os.path.join(os.path.dirname(os.path.join(k.ROOT, f)), target.split("#")[0]))
                        if not os.path.exists(path):
                            bad.append(f"{f} -> {target}")
                else:
                    m = re.search(r"Last verified:\s*(\d{4}-\d{2}-\d{2})", text)
                    if m and m.group(1) < since:
                        bad.append(f"{f} ({m.group(1)})")
            label = "broken" if t == "md_links" else "not re-dated (`sdlc docs touch <doc>`)"
            return not bad, desc + (f" -- {label}: {'; '.join(bad[:6])}" if bad else "")
        if t == "committed":
            dirs = [(".", k.ROOT)] if os.path.exists(os.path.join(k.ROOT, ".git")) else []
            dirs += [(r["name"], r["abs"]) for r in k.workspace_repos(k.config())]
            dirty = []
            for n, d in dirs:
                paths = [x for x in c["paths"] if os.path.exists(os.path.join(d, x))]
                out = subprocess.run(["git", "status", "--porcelain", "--", *paths], cwd=d, capture_output=True,
                                     text=True).stdout.strip() if paths else ""
                if out:
                    dirty.append(f"{n}: {len(out.splitlines())} file(s)")
            return not dirty, desc + (f" (uncommitted in {'; '.join(dirty)})" if dirty else "")
        if t == "testcases_written":
            if not req:
                return False, desc + " (no requirement)"
            import testcases
            ok, problems, summary = testcases.check_req(k, req)
            return ok, desc + f" ({summary}" + ("" if ok else ": " + "; ".join(problems[:4])) + ")"
        if t == "review_recorded":
            rv = k.read_review(rid) if rid else None
            if not rv:
                return False, desc + f" (nothing recorded for {rid})"
            if rv.get("waived"):
                return True, desc + f" (waived: {rv['waived']})"
            left = rv.get("important", 0) - rv.get("fixed", 0)
            return left <= 0, desc + (f" ({left} important finding(s) not fixed: fix them, or record "
                                      f"`--waive \"reason\"` so the human reviewer sees why)" if left > 0 else
                                      f" ({rv.get('found', 0)} found, {rv.get('fixed', 0)} fixed in "
                                      f"{rv.get('rounds', 1)} round(s))")
        if t == "doc_verified":
            p = os.path.join(k.ROOT, c["path"])
            text = open(p).read() if os.path.exists(p) else ""
            m = re.search(r"Last verified:\s*(\d{4}-\d{2}-\d{2})", text)
            if not m:
                return False, desc
            age = (dt.date.today() - dt.date.fromisoformat(m.group(1))).days
            return (c.get("max_age_days") is None or age <= c["max_age_days"]), desc
    except Exception as e:
        return False, f"{desc} (error: {e})"
    return False, f"unknown check '{t}'"


def ran_tests_for(rid, output):
    """True if the test output names a test of this requirement (REQ-001:S1, REQ_001_S1, AS-123 ...).
    Without a requirement there is nothing to look for, so any failure counts."""
    if not rid or "-" not in rid:
        return True
    prefix, num = rid.rsplit("-", 1)
    return bool(re.search(rf"{re.escape(prefix)}[-_]{re.escape(num)}\b", output))


# ------------------------------------------------------------------------ gates

def gate_applies(k, a, g):
    """A gate applies unless a `when` condition rules it out. `autopilot: false` gates are skipped in headless
    autopilot runs (SDLC_AUTOPILOT=1), where nobody can answer; the risk-gate and Jira approval cover those runs."""
    when = g.get("when") or {}
    if when.get("autopilot") is False and os.environ.get("SDLC_AUTOPILOT"):
        return False
    if "risk" in when and risk_of(k, a) not in when["risk"]:
        return False
    return True


def risk_of(k, a):
    rid = req_id(k, a)
    req = k.get_req(rid) if rid else None
    if not req:
        return "unknown"
    tier, _ = k.risk_tier(k.scope_paths(req), k.config())
    return tier


def approval(a, step_id, gate_id):
    return (a.get("approvals", {}).get(step_id, {}) or {}).get(gate_id)


def pending_gates(k, d, step, a):
    out = []
    for g in step.get("gates", []):
        if g["type"] == "human-approve" and not (approval(a, step["id"], g["id"]) or {}).get("approved"):
            out.append(g)
    return out


def check_gate(k, d, step, a, g):
    """Return (ok, message, needs_human)."""
    if g["type"] == "human-approve":
        if not gate_applies(k, a, g):
            return True, f"{g['id']}: not needed here (auto-approved and recorded)", False
        ap = approval(a, step["id"], g["id"])
        if ap and ap.get("approved"):
            return True, f"{g['id']}: approved by the user at {ap['at']}", False
        if ap:
            return False, f"{g['id']}: the user answered \"{ap['answer']}\". Address it, then ask again.", True
        return False, f"{g['id']}: waiting for the user's approval of {g.get('what', 'this step')}", True
    if g["type"] == "risk-gate":
        cfg = k.config()
        tier = risk_of(k, a)
        if tier not in cfg["autopilot"]["plan_approval_for"]:
            return True, f"risk: {tier} (no approval needed)", False
        if any((v or {}).get("approved") for v in (a.get("approvals", {}).get(step["id"], {}) or {}).values()):
            return True, f"risk: {tier}, approved by the user in this step", False
        rid = req_id(k, a)
        req = k.get_req(rid) if rid else None
        if req and k.plan_approved(req, cfg):
            return True, f"risk: {tier}, plan approved in Jira", False
        return False, f"risk: {tier}. Needs a human approval in this step (or `{k.TOOL} escalate {rid} --plan`).", True
    return False, f"unknown gate type {g['type']}", False


def mark_gates_asked(k, questions):
    """Called by the PreToolUse hook when an approval question is about to be shown: the wait for a person starts."""
    st = load_state(k)
    d, step, a = current_step(k, st)
    if not step:
        return
    text = json.dumps(questions or [])
    hit = [g["id"] for g in step.get("gates", []) if g["type"] == "human-approve" and GATE_TOKEN.format(id=g["id"]) in text]
    for gid in hit:
        a.setdefault("gates_asked", {}).setdefault(step["id"], {})[gid] = now()
    if hit:
        save_state(k, st)


def record_answers(k, questions, answers):
    """Called by the PostToolUse hook on AskUserQuestion. Records answers to questions carrying a gate token."""
    st = load_state(k)
    d, step, a = current_step(k, st)
    if not step:
        return []
    recorded = []
    gate_ids = {g["id"] for g in step.get("gates", []) if g["type"] == "human-approve"}
    for q in questions or []:
        text = q.get("question", "") if isinstance(q, dict) else str(q)
        for gid in gate_ids:
            if GATE_TOKEN.format(id=gid) in text:
                ans = answers.get(text)
                if ans is None:
                    continue
                ans = ", ".join(ans) if isinstance(ans, list) else str(ans)
                at = now()
                rec = {"approved": ans.strip().lower().startswith("approve"), "answer": ans[:500], "at": at, "by": "user"}
                asked = (a.get("gates_asked", {}).get(step["id"]) or {}).get(gid)
                if asked:
                    rec["asked_at"] = asked
                    rec["wait_s"] = max(0, int((dt.datetime.fromisoformat(at) - dt.datetime.fromisoformat(asked))
                                               .total_seconds()))
                a.setdefault("approvals", {}).setdefault(step["id"], {})[gid] = rec
                if rec["approved"] and asked:
                    a["gates_asked"][step["id"]].pop(gid, None)
                k.log_event(req_id(k, a), {"event": "gate_answered", "workflow": a["workflow"], "step": step["id"],
                                           "gate": gid, "approved": rec["approved"],
                                           **({"wait_s": rec["wait_s"]} if "wait_s" in rec else {})})
                recorded.append((gid, ans))
    if recorded:
        save_state(k, st)
    return recorded


def approve_from_terminal(k, gate_id=None, reject=False, note="", tty_in=None, tty_out=None):
    """`sdlc workflow approve`: a person records a gate answer in their own terminal. This is how approvals work in
    tools without Claude's question hook (Codex, Antigravity, Cursor, by hand). The answer is read from the
    terminal itself, so a command run without one (as AI tools usually run them) can't approve. Returns (code, text)."""
    st = load_state(k)
    d, step, a = current_step(k, st)
    if not step:
        return 1, "No workflow is running."
    open_gates = [g for g in pending_gates(k, d, step, a) if gate_applies(k, a, g) and g["type"] == "human-approve"]
    if not open_gates:
        return 1, f"Nothing to approve in {position(d, a)}."
    if gate_id:
        open_gates = [g for g in open_gates if g["id"] == gate_id]
        if not open_gates:
            return 1, f"No open gate '{gate_id}' in this step."
    if len(open_gates) > 1:
        return 1, "Several gates are open; name one: " + ", ".join(g["id"] for g in open_gates)
    g = open_gates[0]
    if tty_in is None:
        if not sys.stdin.isatty():
            return 4, ("Approvals need a person at a terminal: run `sdlc workflow approve` yourself in your own "
                       "terminal. An AI tool must not run it for you.")
        try:
            tty_in, tty_out = open("/dev/tty"), open("/dev/tty", "w")
        except OSError:
            return 4, "Approvals need a person at a terminal (no /dev/tty here)."
    verb = "reject" if reject else "approve"
    tty_out.write(f"{position(d, a)}\nGate [{g['id']}]: {g.get('what', 'the result of this step')}\n"
                  f"Type '{verb}' to {verb} it (anything else cancels): ")
    tty_out.flush()
    if (tty_in.readline() or "").strip().lower() != verb:
        return 1, "Cancelled; nothing recorded."
    import neutral
    at = now()
    rec = {"approved": not reject, "answer": ("Reject" if reject else "Approve") + (f": {note}" if note else ""),
           "at": at, "by": "user", "via": "terminal", "agent": neutral.agent_name()}
    rec["answer"] = rec["answer"][:500]
    asked = (a.get("gates_asked", {}).get(step["id"]) or {}).get(g["id"])
    if asked:
        rec["asked_at"] = asked
        rec["wait_s"] = max(0, int((dt.datetime.fromisoformat(at) - dt.datetime.fromisoformat(asked)).total_seconds()))
        if not reject:
            a["gates_asked"][step["id"]].pop(g["id"], None)
    a.setdefault("approvals", {}).setdefault(step["id"], {})[g["id"]] = rec
    k.log_event(req_id(k, a), {"event": "gate_answered", "workflow": a["workflow"], "step": step["id"], "gate": g["id"],
                               "approved": rec["approved"], "via": "terminal",
                               **({"wait_s": rec["wait_s"]} if "wait_s" in rec else {})})
    save_state(k, st)
    if reject:
        return 0, f"Recorded: {g['id']} rejected. Tell the agent what to change."
    return 0, f"Recorded: {g['id']} approved. The agent can now run `sdlc workflow next`."


# --------------------------------------------------------------------- commands

def attach_req(k, rid):
    """Link a requirement to the running workflow (called by `sdlc new` and `sdlc pick`)."""
    if not os.path.exists(state_path(k)):
        return
    st = load_state(k)
    a = st.get("active")
    if a and not a.get("req"):
        a["req"] = rid
        save_state(k, st)


def start(k, name, ticket=None, inputs=None, from_step=None):
    st = load_state(k)
    if st.get("active"):
        d, _, a = current_step(k, st)
        raise RuntimeError(f"A workflow is already running ({position(d, a) if d else a['workflow']}). "
                           f"Resume it, or `{k.TOOL} workflow abort` first.")
    d = get_def(name)
    idx = 0
    a = {"workflow": name, "title": d["title"], "step": 0, "req": ticket, "inputs": inputs or {},
         "started": now(), "branch": k.current_branch(), "approvals": {}, "history": []}
    if from_step == "auto":
        idx = resume_point(k, d, a)
    elif from_step:
        ids = [s["id"] for s in d["steps"]]
        if from_step not in ids:
            raise KeyError(f"{name} has no step '{from_step}' (steps: {', '.join(ids)})")
        idx = ids.index(from_step)
    a["step"] = idx
    a["history"] = [{"step": s["id"], "skipped": True} for s in d["steps"][:idx]]
    st["active"] = a
    save_state(k, st)
    return a


def resume_point(k, d, a):
    """Index of the first step that isn't evidently done, for picking up work that was started outside a workflow.
    A step counts as done only when it has cheap exit checks, they all pass, and no human gate is still owed;
    steps checked only by commands (tests, build) are where we stop, since their checks run at `workflow next`."""
    for i, step in enumerate(d["steps"]):
        cheap = [c for c in step.get("exit", []) if c["check"] in CHEAP_CHECKS]
        if not cheap or not all(run_check(k, a, c)[0] for c in cheap):
            return i
        if any(g["type"] == "human-approve" and gate_applies(k, a, g) for g in step.get("gates", [])):
            return i
        if any(g["type"] == "risk-gate" and not check_gate(k, d, step, a, g)[0] for g in step.get("gates", [])):
            return i
    return len(d["steps"]) - 1


def evaluate(k, cheap_only=False):
    """Run exit checks and gates of the current step. Returns (results, gates, all_ok, needs_human)."""
    st = load_state(k)
    d, step, a = current_step(k, st)
    results = [run_check(k, a, c, cheap_only) for c in step.get("exit", [])]
    gates = [check_gate(k, d, step, a, g) for g in step.get("gates", [])] if not cheap_only else []
    ok = all(r[0] is not False for r in results) and all(g[0] for g in gates)
    needs_human = any(g[2] for g in gates if not g[0]) and all(r[0] is not False for r in results)
    return results, gates, ok, needs_human


def advance(k):
    """Validate the current step and move on. Returns (exit_code, text)."""
    st = load_state(k)
    d, step, a = current_step(k, st)
    if not a:
        return 1, "No workflow is running. Use /sdlc to start one."
    results, gates, ok, needs_human = evaluate(k)
    lines = [position(d, a)]
    lines += [f"  [{'ok' if r[0] else ('--' if r[0] is None else 'NO')}] {r[1]}" for r in results]
    lines += [f"  [{'ok' if g[0] else 'NO'}] gate {g[1]}" for g in gates]
    if not ok:
        lines.append("Step not complete." + (" Waiting for the user (gate)." if needs_human else ""))
        rid = req_id(k, a)
        if needs_human:      # remember when the gate was first asked for, so the wait for a person can be measured
            for g in pending_gates(k, d, step, a):
                if gate_applies(k, a, g):
                    a.setdefault("gates_asked", {}).setdefault(step["id"], {}).setdefault(g["id"], now())
        else:                # each failed `workflow next` is rework the checks caught; count it per step
            failed = [r[1][:200] for r in results if r[0] is False]
            a.setdefault("failed_checks", []).append({"step": step["id"], "at": now(), "checks": failed})
            k.log_event(rid, {"event": "step_check_failed", "workflow": a["workflow"], "step": step["id"],
                              "attempt": sum(1 for x in a["failed_checks"] if x["step"] == step["id"]),
                              "checks": failed})
        save_state(k, st)
        return (3 if needs_human else 1), "\n".join(lines)
    for g in step.get("gates", []):      # record auto-approvals so the history shows why a gate passed
        if g["type"] == "human-approve" and not approval(a, step["id"], g["id"]):
            a.setdefault("approvals", {}).setdefault(step["id"], {})[g["id"]] = {"approved": True, "auto": True,
                                                                                "at": now(), "by": "rule"}
    if not a.get("req") and k.active_req_id():
        a["req"] = k.active_req_id()
    a["history"].append({"step": step["id"], "done": now()})
    if a["step"] + 1 >= len(d["steps"]):
        st["finished"].append({**a, "ended": now(), "outcome": "completed"})
        st["active"] = None
        save_state(k, st)
        lines.append(f"{d['title']} complete.")
        cfg = k.config()
        if cfg.get("state_tracking", "committed") == "committed" and not k.is_protected(k.current_branch(), cfg):
            k.commit_tracker(req_id(k, a) or d["id"], f"{d['title'].lower()} workflow complete")   # keep the tree clean
        return 0, "\n".join(lines)
    a["step"] += 1
    save_state(k, st)
    lines.append("Step complete.\n")
    lines.append(card(k))
    return 0, "\n".join(lines)


def abort(k, reason=""):
    st = load_state(k)
    a = st.get("active")
    if not a:
        return "No workflow is running."
    st["finished"].append({**a, "ended": now(), "outcome": "aborted", "reason": reason})
    st["active"] = None
    save_state(k, st)
    return f"Aborted {a['title']} at step {a['step'] + 1}."


# --------------------------------------------------------------- step guards

def path_allowed(k, a, step, relpath):
    """Return None if the step allows editing relpath, else the reason."""
    allowed = step.get("allowed", ["read"])
    if "edit:any" in allowed:
        return None
    cfg = k.config()
    if "edit:sdlc" in allowed and (re.match(r"^(?:[^/]+/)?\.sdlc/", relpath) or relpath == "CLAUDE.md"):
        return None
    if "edit:docs" in allowed and (relpath.endswith(".md") or relpath.startswith("docs/")):
        return None
    if "edit:tests" in allowed and k.is_test_path(relpath, cfg):
        return None
    if "edit:scope" in allowed:
        if k.is_test_path(relpath, cfg) and "edit:tests" not in allowed:
            return "not allowed"         # e.g. refactoring: the tests are the fixed point
        rid = req_id(k, a)
        req = k.get_req(rid) if rid else None
        if req is None or not req.scope or k.gmatch(relpath, req.scope):
            return None      # the v1 scope guard decides
    return "not allowed"


def bash_allowed(k, step, cmd):
    allowed = step.get("allowed", ["read"])
    if re.search(r"\bgit\s+commit\b", cmd) and "git:commit" not in allowed and "edit:any" not in allowed:
        return "committing"
    if re.search(r"\bgit\s+push\b", cmd) and "git:push" not in allowed:
        return "pushing"
    return None


# --------------------------------------------------------------- project state

def suggest_workflow(req):
    """The workflow that fits a requirement started outside a workflow (v1, or before an abort)."""
    kind = (req.meta.get("type") or req.meta.get("ticket_type") or "").lower()
    return {"bug": "bugfix", "hotfix": "hotfix", "refactor": "refactor"}.get(kind, "feature")


def project_status(k):
    st = load_state(k) if os.path.isdir(k.SDLC) else {"active": None}
    d, step, a = current_step(k, st) if os.path.isdir(k.SDLC) else (None, None, None)
    reqs = k.load_reqs() if os.path.isdir(k.SDLC) else []
    return {
        "set_up": os.path.isdir(k.SDLC),
        "branch": k.current_branch(),
        "active_workflow": ({"id": a["workflow"], "title": a["title"], "step": a["step"] + 1,
                             "steps": len(d["steps"]) if d else None, "step_title": step["title"] if step else None,
                             "position": position(d, a) if d else None, "req": req_id(k, a)} if a else None),
        "active_requirement": k.active_req_id() if os.path.isdir(k.SDLC) else None,
        "open_requirements": [{"id": r.id, "title": r.title, "status": r.status, "workflow": suggest_workflow(r)}
                              for r in reqs if r.status in ("draft", "active", "blocked")
                              and not (a and req_id(k, a) == r.id)],
        "escalations": [{"id": r.id, "title": r.title} for r in reqs if r.status == "blocked"],
        "in_review": [{"id": r.id, "title": r.title} for r in reqs if r.status == "in-review"],
        "workflows": [{"id": w["id"], "title": w["title"], "group": w.get("menu", {}).get("group"),
                       "label": w.get("menu", {}).get("label", w["title"]),
                       "description": w.get("menu", {}).get("description", "")} for w in load_defs().values()],
    }
