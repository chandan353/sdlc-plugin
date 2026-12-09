#!/usr/bin/env python3
"""SDLC kit for Claude Code: requirement tracker, work guards, change log,
scenario-based development and env-file manager. Standard library only.

CLI:   sdlc <command> ...      (the plugin's bin/sdlc; run with -h for help)
Hooks: python3 core/sdlc.py hook <pre|post|stop|session>   (stdin = hook JSON)
Legacy installs copy this file to .claude/sdlc/sdlc.py inside the repo.
"""
import argparse
import datetime as dt
import fnmatch
import json
import os
import re
import shutil
import signal
import subprocess
import sys


def find_root():
    if os.environ.get("CLAUDE_PROJECT_DIR"):
        return os.path.abspath(os.environ["CLAUDE_PROJECT_DIR"])
    d = os.getcwd()               # nearest folder with .sdlc/ (a workspace parent above several repos)
    while True:
        if os.path.isdir(os.path.join(d, ".sdlc")):
            return d
        up = os.path.dirname(d)
        if up == d:
            break
        d = up
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True).stdout.strip()
        if out:
            return out
    except Exception:
        pass
    return os.getcwd()


ROOT = find_root()
SDLC = os.path.join(ROOT, ".sdlc")
REQ_DIR = os.path.join(SDLC, "requirements")
SCN_DIR = os.path.join(SDLC, "scenarios")
LOG_DIR = os.path.join(SDLC, "changelog")
ACTIVE = os.path.join(SDLC, "active")
REGISTRY = os.path.join(SDLC, "registry.json")
ENV_SCHEMA = os.path.join(SDLC, "env.schema.json")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# Legacy installs live at <repo>/.claude/sdlc/sdlc.py; the plugin puts `sdlc` on Claude's PATH.
LEGACY = os.path.basename(os.path.dirname(HERE)) == ".claude"
TOOL = "python3 .claude/sdlc/sdlc.py" if LEGACY else "sdlc"
PICK = "/pick" if LEGACY else "/sdlc:pick"        # plugin commands are namespaced
STEERING = os.path.join(HERE, "steering.md") if not LEGACY else os.path.join(os.path.dirname(HERE), "steering", "sdlc.md")
ID_RX = r"(?:REQ|[A-Z][A-Z0-9]+)-\d+"          # REQ-012 or a Jira key such as AS-123


def plugin_version():
    """The plugin's version from .claude-plugin/plugin.json, so events can be compared across releases."""
    try:
        with open(os.path.join(os.path.dirname(HERE), ".claude-plugin", "plugin.json")) as f:
            return json.load(f).get("version")
    except Exception:
        return None


PLUGIN_VERSION = plugin_version()

DEFAULT_CONFIG = {
    # How out-of-scope edits are handled: block | ask | warn | off
    "mode": "block",
    "require_active_requirement": True,
    "base_branch": "main",
    # Paths that never need an active requirement
    "always_allowed": [".sdlc/**", "CLAUDE.md"],
    "test_globs": ["tests/**", "test/**", "**/__tests__/**", "**/*.test.*",
                   "**/*.spec.*", "**/test_*.py", "**/*_test.*"],
    # Run before `done`; {req} is replaced by the requirement id. Empty = skip.
    "test_command": "",
    # only commits after this date must carry a REQ id (history before adoption is ignored)
    "enforce_since": "",
    # false = scenarios without automated tests are reported but don't block `done`
    "require_scenario_tests": True,
    # Written test cases (.sdlc/testcases/<REQ>.md) before the automated tests; checked at ship and in CI
    "require_test_cases": True,
    "require_negative_test_case": True,
    "env_safe_suffixes": [".example", ".sample", ".template", ".schema.json"],
    "block_env_reads": True,
    # Workflow state (.sdlc/state.json) and token usage (.sdlc/usage/): "committed" (resume on any machine) or "local"
    "state_tracking": "committed",
    # Optional price table for `sdlc usage`, USD per million tokens by model-name prefix, e.g.
    # {"claude-opus": {"input": 15, "output": 75, "cache_write": 18.75, "cache_read": 1.5}}. Empty = tokens only.
    "pricing": {},
    # Which changed paths make a project doc stale, e.g. {"architecture.md": ["**/migrations/**", "api/src/routes/**"]}.
    # Workflows check that a doc's "Last verified" date was refreshed when such paths change.
    "docs_map": {},

    # ---- project standards (written by `sdlc setup`)
    "primary_branch": "main",            # production branch, PR-only
    "integration_branch": "",            # e.g. "develop"; empty = PRs go straight to primary
    "protected_branches": ["main", "master", "develop", "release/*", "campaign/*"],
    "branch_types": {"Bug": "fix", "Story": "feature", "Task": "feature", "Sub-task": "feature",
                     "Improvement": "feature", "Chore": "chore", "Spike": "chore", "Hotfix": "hotfix"},
    "build_command": "",
    "lint_command": "",

    # ---- Jira (credentials come from env: JIRA_EMAIL + JIRA_API_TOKEN, or a PAT in JIRA_API_TOKEN)
    "jira": {
        "base_url": "",                  # https://yourcompany.atlassian.net (or env JIRA_BASE_URL)
        "project_key": "",
        "api_version": "3",              # "3" = Jira Cloud, "2" = Server/Data Center
        "acceptance_criteria_field": "", # custom field id if ACs live outside the description
        "statuses": {"start": "In Progress", "review": "In Review", "blocked": "Blocked"},
        "ready_jql": "project = {project} AND statusCategory = \"To Do\" AND labels = ai-ready ORDER BY priority DESC, created ASC",
        "plan_approved_label": "ai-plan-approved",
    },

    # ---- autopilot: when must a human step in?
    "autopilot": {
        "risk_high": ["**/payment*", "**/razorpay*", "**/auth*", "**/jwt*", "prisma/**", "**/migrations/**",
                      "**/invoice*", "**/mailer*", "**/*.env*", "package.json", "**/middleware*"],
        "risk_medium": ["src/routes/**", "src/controllers/**", "src/services/**", "lib/api.*", "context/**"],
        "plan_approval_for": ["high"],   # tiers that pause for a human before coding
        "min_acceptance_criteria": 1,    # fewer than this in the ticket = not ready
        "max_fix_attempts": 3,
    },
    # Bash commands nobody (human-in-chat or autopilot) may run through Claude
    "blocked_commands": [r"\bgh\s+pr\s+merge\b", r"\bgit\s+push\b[^|;&]*\s(--force\b|-f\b|--force-with-lease\b)",
                         r"\bprisma\s+migrate\s+deploy\b", r"\bnpm\s+publish\b", r"\bgit\s+reset\s+--hard\s+origin/"],
}
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "dist", "build",
             "__pycache__", ".sdlc", ".next", "target", ".tox"}


# ---------------------------------------------------------------- helpers

def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def sh(*args, strip=True, cwd=None):
    try:
        r = subprocess.run(args, cwd=cwd or ROOT, capture_output=True, text=True, timeout=20)
        return r.stdout.strip() if strip else r.stdout
    except Exception:
        return ""


def config(path=None):
    cfg = dict(DEFAULT_CONFIG)
    p = path or os.path.join(SDLC, "config.json")
    if os.path.exists(p):
        try:
            with open(p) as f:
                user = json.load(f)
            for k, v in user.items():       # merge nested sections instead of replacing them
                cfg[k] = {**cfg[k], **v} if isinstance(v, dict) and isinstance(cfg.get(k), dict) else v
            if "base_branch" in user and "primary_branch" not in user:
                cfg["primary_branch"] = user["base_branch"]
        except Exception as e:
            print(f"sdlc: bad .sdlc/config.json ({e}); using defaults", file=sys.stderr)
    for name, r in ((cfg.get("workspace") or {}).get("repos") or {}).items():     # repo risk globs, prefixed
        path = (r.get("path") or name).strip("/")
        for tier in ("risk_high", "risk_medium"):
            cfg["autopilot"] = {**cfg["autopilot"],
                                tier: cfg["autopilot"][tier] + [f"{path}/{g}" for g in r.get(tier, [])]}
    return cfg


def gmatch(path, patterns):
    """Return the first glob that matches path ('**' spans directories)."""
    path = path.replace(os.sep, "/")
    for p in patterns or []:
        if fnmatch.fnmatch(path, p) or (p.startswith("**/") and fnmatch.fnmatch(path, p[3:])):
            return p
    return None


def rel(path):
    return os.path.relpath(os.path.abspath(os.path.join(ROOT, path)), ROOT).replace(os.sep, "/")


def current_branch(cwd=None):
    return sh("git", "rev-parse", "--abbrev-ref", "HEAD", cwd=cwd)


def work_branch(rid=None):
    """The branch the work is on. In a workspace the parent folder usually isn't a git repo, so this is the branch
    of the first repo the requirement touches (or of the first workspace repo)."""
    br = current_branch()
    if br and br != "HEAD":
        return br
    cfg = config()
    repos = workspace_repos(cfg)
    if not repos:
        return br
    req = get_req(rid or active_req_id() or "") if (rid or active_req_id()) else None
    for r in (req_repos(req, cfg) if req else []) or repos:
        b = current_branch(r["abs"])
        if b and b != "HEAD":
            return b
    return br


# ------------------------------------------------------------- workspace
# A workspace is a parent folder holding several git repos (e.g. frontend + backend) worked as one project.
# .sdlc/ lives in the parent; config "workspace": {"repos": {"backend": {"path": "backend", ...}}}.
# Paths in requirements (scope, protected) are relative to the parent, e.g. backend/src/**.

REPO_KEYS = ("primary_branch", "integration_branch", "protected_branches", "test_command", "lint_command",
             "build_command")


def workspace_repos(cfg):
    out = []
    for name, r in sorted(((cfg.get("workspace") or {}).get("repos") or {}).items()):
        path = (r.get("path") or name).strip("/")
        rc = {k: r.get(k, cfg.get(k)) for k in REPO_KEYS}
        out.append({"name": name, "path": path, "abs": os.path.join(ROOT, path), **rc,
                    "risk_high": r.get("risk_high", []), "risk_medium": r.get("risk_medium", [])})
    return out


def repo_for_path(relpath, cfg):
    best = None
    for r in workspace_repos(cfg):
        if relpath == r["path"] or relpath.startswith(r["path"] + "/"):
            if not best or len(r["path"]) > len(best["path"]):
                best = r
    return best


def repo_for_dir(absdir, cfg):
    r = os.path.relpath(os.path.abspath(absdir), ROOT).replace(os.sep, "/")
    return None if r.startswith("..") else repo_for_path(r, cfg) if r != "." else None


def req_repos(req, cfg):
    """Repos a requirement touches: `repos:` in its frontmatter, else derived from its scope globs."""
    repos = workspace_repos(cfg)
    names = req.meta.get("repos") if req else None
    if isinstance(names, str):
        names = [n.strip() for n in names.split(",") if n.strip()]
    if names:
        return [r for r in repos if r["name"] in names]
    return [r for r in repos if any(g == r["path"] or g.startswith(r["path"] + "/") for g in (req.scope if req else []))]


def repo_cfg(cfg, repo):
    return {**cfg, **{k: repo[k] for k in REPO_KEYS}} if repo else cfg


def detect_repos(root):
    """Child folders (up to two levels) that are git repos."""
    found = []
    for dirpath, dirs, _ in os.walk(root):
        depth = 0 if dirpath == root else os.path.relpath(dirpath, root).count(os.sep) + 1
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        if dirpath != root and os.path.exists(os.path.join(dirpath, ".git")):
            found.append(os.path.relpath(dirpath, root).replace(os.sep, "/"))
            dirs[:] = []
        if depth >= 2:
            dirs[:] = []
    return sorted(found)


def read_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")


# ----------------------------------------------------------- requirements

def strip_comment(s):
    return re.sub(r"\s+#.*$", "", s).strip()


class Req:
    def __init__(self, path):
        self.path = path
        with open(path) as f:
            self.text = f.read()
        self.meta, self.body = {}, self.text
        m = re.match(r"^---\n(.*?)\n---\n?(.*)$", self.text, re.S)
        if m:
            self.body = m.group(2)
            key = None
            for line in m.group(1).splitlines():
                if not line.strip() or line.lstrip().startswith("#"):
                    continue
                item = re.match(r"^\s+-\s+(.*)$", line)
                if item and key:
                    if not isinstance(self.meta.get(key), list):
                        self.meta[key] = []
                    self.meta[key].append(strip_comment(item.group(1)).strip("'\""))
                    continue
                kv = re.match(r"^([\w-]+):\s*(.*)$", line)
                if kv:
                    key, val = kv.group(1), strip_comment(kv.group(2))
                    if val.startswith("[") and val.endswith("]"):
                        self.meta[key] = [v.strip().strip("'\"") for v in val[1:-1].split(",") if v.strip()]
                    else:
                        self.meta[key] = val.strip("'\"")
        self.acs = []
        for i, (mark, text) in enumerate(re.findall(r"^\s*-\s+\[([ xX])\]\s+(.*)$", self.body, re.M), 1):
            m2 = re.match(r"(AC[\w.-]*)\s*[:\-]\s*(.*)", text)
            self.acs.append({"id": m2.group(1) if m2 else f"AC{i}",
                             "text": m2.group(2) if m2 else text,
                             "done": mark.lower() == "x"})

    id = property(lambda s: s.meta.get("id") or os.path.basename(s.path)[:-3])
    title = property(lambda s: s.meta.get("title", ""))
    status = property(lambda s: s.meta.get("status", "draft"))
    scope = property(lambda s: s.meta.get("scope") or [])
    protected = property(lambda s: s.meta.get("protected") or [])
    open_acs = property(lambda s: [a for a in s.acs if not a["done"]])
    relpath = property(lambda s: rel(s.path))

    def section(self, name):
        m = re.search(rf"^##\s+{re.escape(name)}\s*\n(.*?)(?=^##\s|\Z)", self.body, re.M | re.S)
        return m.group(1).strip() if m else ""


def req_path(rid):
    return os.path.join(REQ_DIR, f"{rid}.md")


def get_req(rid):
    return Req(req_path(rid)) if rid and os.path.exists(req_path(rid)) else None


def load_reqs():
    if not os.path.isdir(REQ_DIR):
        return []
    return [Req(os.path.join(REQ_DIR, f)) for f in sorted(os.listdir(REQ_DIR))
            if re.match(rf"{ID_RX}\.md$", f)]


def active_req_id():
    """Branch name wins (feature/REQ-012-x), then .sdlc/active."""
    m = re.search(ID_RX, current_branch() or "")
    if m and os.path.exists(req_path(m.group(0))):
        return m.group(0)
    if os.path.exists(ACTIVE):
        with open(ACTIVE) as f:
            rid = f.read().strip()
        if rid and os.path.exists(req_path(rid)):
            return rid
    return None


def set_meta(path, key, value):
    with open(path) as f:
        text = f.read()
    m = re.match(r"^(---\n)(.*?)(\n---\n?)", text, re.S)
    if not m:
        return
    fm = m.group(2)
    if re.search(rf"^{key}:", fm, re.M):
        fm = re.sub(rf"^{key}:.*$", f"{key}: {value}", fm, count=1, flags=re.M)
    else:
        fm += f"\n{key}: {value}"
    with open(path, "w") as f:
        f.write(m.group(1) + fm + m.group(3) + text[m.end():])


# -------------------------------------------------------------- changelog

def log_path(rid):
    return os.path.join(LOG_DIR, f"{rid or 'UNTRACKED'}.jsonl")


_USER = []


def git_user():
    """Who is running this (git user.email), so each change and requirement can be traced to a person."""
    if not _USER:
        _USER.append((os.environ.get("SDLC_USER") or sh("git", "config", "user.email") or "").lower())
    return _USER[0]


def log_event(rid, entry):
    os.makedirs(LOG_DIR, exist_ok=True)
    import neutral
    try:
        branch = work_branch(rid)
    except Exception:
        branch = current_branch()
    entry = {"ts": now(), "req": rid or "UNTRACKED", "branch": branch, "user": git_user(),
             "agent": neutral.agent_name(), **({"plugin_version": PLUGIN_VERSION} if PLUGIN_VERSION else {}), **entry}
    with open(log_path(rid), "a") as f:
        f.write(json.dumps(entry) + "\n")


def read_log(rid=None):
    paths = [log_path(rid)] if rid else (
        [os.path.join(LOG_DIR, f) for f in os.listdir(LOG_DIR) if f.endswith(".jsonl")]
        if os.path.isdir(LOG_DIR) else [])
    out = []
    for p in paths:
        if os.path.exists(p):
            with open(p) as f:
                for line in f:
                    try:
                        out.append(json.loads(line))
                    except Exception:
                        pass
    return sorted(out, key=lambda e: e.get("ts", ""))


def summarize_change(tool, ti):
    def n(s):
        return len((s or "").splitlines())
    if tool == "Write":
        return f"wrote {n(ti.get('content'))} lines"
    if tool == "Edit":
        return f"-{n(ti.get('old_string'))} +{n(ti.get('new_string'))} lines"
    if tool == "MultiEdit":
        eds = ti.get("edits") or []
        return f"{len(eds)} edits, -{sum(n(e.get('old_string')) for e in eds)} +{sum(n(e.get('new_string')) for e in eds)} lines"
    return tool


# -------------------------------------------------------------- scenarios

def scenario_file(rid):
    return os.path.join(SCN_DIR, f"{rid}.feature")


def parse_scenarios(rid):
    p = scenario_file(rid)
    if not os.path.exists(p):
        return []
    out, tags = [], []
    with open(p) as f:
        for line in f:
            s = line.strip()
            if s.startswith("@"):
                tags += s.split()
            elif re.match(r"Scenario( Outline)?:", s):
                sid = next((t[1:] for t in tags if re.match(r"@S\d+$", t)), f"S{len(out) + 1}")
                out.append({"id": sid, "name": s.split(":", 1)[1].strip(), "tags": tags})
                tags = []
            elif s and not s.startswith("#"):
                tags = []
    return out


def is_test_path(r, cfg):
    """Test-glob match, also relative to the file's repo in a workspace (backend/tests/x.py matches tests/**)."""
    if gmatch(r, cfg["test_globs"]):
        return True
    repo = repo_for_path(r, cfg) if cfg.get("workspace") else None
    return bool(repo and gmatch(r[len(repo["path"]) + 1:], cfg["test_globs"]))


def iter_test_files(cfg):
    for dirpath, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fn in files:
            r = rel(os.path.join(dirpath, fn))
            if is_test_path(r, cfg):
                yield r


def scenario_coverage(rid, cfg=None):
    """Map each scenario to the test files that reference REQ-001:S1 / AS-123:S1 (or REQ_001_S1 etc.)."""
    cfg = cfg or config()
    scns = parse_scenarios(rid)
    if not scns:
        return []
    prefix, num = rid.rsplit("-", 1)
    files = {}
    for t in iter_test_files(cfg):
        try:
            with open(os.path.join(ROOT, t), errors="ignore") as f:
                files[t] = f.read()
        except Exception:
            pass
    for s in scns:
        rx = re.compile(rf"{prefix}[-_]{num}[:_\-/ ]{s['id']}\b")
        s["tests"] = [t for t, body in files.items() if rx.search(body)]
    return scns


# -------------------------------------------------------------------- env

ENV_TOKEN = re.compile(r"(?:^|[\s/'\"=<>|;&(:,])(\.env(?:\.[\w.-]+)?)(?![\w])")


def is_env_file(path):
    b = os.path.basename(path)
    return b == ".env" or b.startswith(".env.")


def is_safe_env(path, cfg):
    return any(path.endswith(s) for s in cfg["env_safe_suffixes"])


def env_files(cfg, include_safe=False):
    out = []
    for fn in sorted(os.listdir(ROOT)):
        if is_env_file(fn) and os.path.isfile(os.path.join(ROOT, fn)) and not fn.endswith(".bak"):
            if include_safe or not is_safe_env(fn, cfg):
                out.append(fn)
    return out


def parse_env(path):
    data = {}
    if not os.path.exists(path):
        return data
    with open(path) as f:
        for line in f:
            m = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", line)
            if m:
                v = m.group(2).strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
                    v = v[1:-1]
                else:
                    v = re.sub(r"(^|\s+)#.*$", "", v)
                data[m.group(1)] = v
    return data


def mask(v):
    return "<empty>" if not v else f"<set, {len(v)} chars>"


def profile_of(fn):
    return "default" if fn == ".env" else fn[len(".env."):]


# ------------------------------------------------------------ hook output

DENY_RULES = (("outside the scope", "out_of_scope"), ("is protected by", "protected_file"),
              ("protected branch", "protected_branch"), ("holds secrets", "secrets"), ("Direct shell access", "secrets"),
              ("is not part of this step", "step_not_allowed"), ("Plan approval comes from", "tamper"),
              ("Workflow state is changed only", "tamper"), ("must be answered by the user", "tamper"),
              ("No active requirement", "no_requirement"), ("not 'active'", "no_requirement"))


def pre_decision(decision, reason):
    if decision in ("deny", "ask") and os.path.isdir(SDLC):
        try:     # count what the Claude hooks stopped, the same way the git hooks do (source "git")
            rule = next((r for text, r in DENY_RULES if text in reason), "other")
            import workflow as wf
            _, _, a = wf.current_step(sys.modules[__name__])
            log_event(wf.req_id(sys.modules[__name__], a), {"event": "guard_denied", "source": "claude-hook", "rule": rule,
                                        "decision": decision, "reason": reason[:300]})
        except Exception:
            pass
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                             "permissionDecision": decision,
                                             "permissionDecisionReason": reason}}))
    sys.exit(0)


def violation(cfg, reason):
    mode = cfg["mode"]
    if mode == "block":
        pre_decision("deny", reason)
    elif mode == "ask":
        pre_decision("ask", reason)
    elif mode == "warn":
        pre_decision("allow", "[sdlc warning] " + reason)


# ------------------------------------------------------------------ hooks

def is_protected(branch, cfg):
    return bool(branch) and any(fnmatch.fnmatch(branch, p) for p in cfg["protected_branches"])


def git_targets(cmd, cwd):
    """Split a shell command into segments and work out the directory each git call runs in
    (following `cd X &&` and `git -C X`). Yields (segment, directory)."""
    d = cwd or ROOT
    for seg in re.split(r"&&|\|\||;|\n", cmd):
        m = re.match(r"\s*(?:cd|pushd)\s+(['\"]?)([^'\"\s]+)\1\s*$", seg)
        if m:
            d = os.path.normpath(os.path.join(d, os.path.expanduser(m.group(2))))
            continue
        if re.search(r"\bgit\b", seg):
            c = re.search(r"\bgit\s+-C\s+(['\"]?)([^'\"\s]+)\1", seg)
            yield seg, (os.path.normpath(os.path.join(d, c.group(2))) if c else d)


def git_guard(cmd, cfg, cwd=None):
    """Refuse commands that would bypass review: pushes/commits to protected branches, force pushes, merges.
    In a workspace each git call is checked against the branch and rules of the repo it runs in."""
    for rx in cfg["blocked_commands"]:
        if re.search(rx, cmd):
            pre_decision("deny", f"`{cmd.strip()[:80]}` is blocked by project policy (matches {rx}). "
                                 "Merges, force-pushes and production migrations are done by a human.")
    ws = bool(workspace_repos(cfg))
    for seg, gdir in git_targets(cmd, cwd):
        repo = repo_for_dir(gdir, cfg) if ws else None
        rcfg = repo_cfg(cfg, repo)
        if ws and not repo:      # the workspace folder itself only holds .sdlc/ and project docs
            rcfg = {**cfg, "protected_branches": (cfg.get("workspace") or {}).get("protected_branches", [])}
        br = current_branch(gdir)
        where = f" in {repo['name']}" if repo else ""
        for m in re.finditer(r"\bgit\s+(?:-C\s+\S+\s+)?push\b([^|;&]*)", seg):
            args = [x for x in m.group(1).split() if not x.startswith("-")]
            refspecs = args[1:] if args else []
            targets = [r.split(":")[-1].replace("refs/heads/", "").lstrip("+") for r in refspecs]
            if "HEAD" in targets or not targets:
                targets = [br]
            bad = [t for t in targets if is_protected(t, rcfg)]
            if bad:
                pre_decision("deny", f"Pushing to protected branch '{bad[0]}'{where} is not allowed. Push your work "
                                     f"branch and open a PR into {rcfg['integration_branch'] or rcfg['primary_branch']} "
                                     f"instead (`{TOOL} ship <ID>`).")
        if re.search(r"\bgit\s+(?:-C\s+\S+\s+)?(commit|merge|rebase|cherry-pick)\b", seg) and is_protected(br, rcfg):
            pre_decision("deny", f"You are on protected branch '{br}'{where}. Create a work branch first "
                                 f"(`{TOOL} pick <TICKET>` or `{TOOL} start <ID> --branch`).")


def hook_pre(data):
    # In a repo that isn't set up, only the secrets guard applies; requirement, scope and branch rules start after setup.
    is_setup = LEGACY or os.path.isdir(SDLC)
    cfg = config()
    tool, ti = data.get("tool_name", ""), data.get("tool_input") or {}

    step_ctx = None
    if os.path.isdir(SDLC):
        import workflow as wf
        d, step, a = wf.current_step(sys.modules[__name__])
        if step:
            step_ctx = (wf, d, step, a)

    if tool == "AskUserQuestion":
        # Answers arrive from the user after this hook runs; answers already present were written by the model.
        if ti.get("answers") and "[gate:" in json.dumps(ti.get("questions") or []):
            pre_decision("deny", "Approval questions must be answered by the user. Ask again without `answers`.")
        if step_ctx:
            try:
                step_ctx[0].mark_gates_asked(sys.modules[__name__], ti.get("questions"))
            except Exception as e:
                print(f"sdlc: {e}", file=sys.stderr)
        return

    if tool == "Bash":
        cmd = ti.get("command", "")
        if is_setup and re.search(r"plan_approved", cmd) and not re.search(r"^\s*(cat|less|head|tail|grep|rg)\b", cmd):
            pre_decision("deny", "Plan approval comes from a human (the Jira label or the workflow's approval question), "
                                 "not from editing the requirement.")
        if is_setup and re.search(r"\.sdlc/state\.json", cmd) and not re.search(r"^\s*(cat|less|head|tail|jq|python3 -m json\.tool)\b", cmd):
            pre_decision("deny", "Workflow state is changed only through the engine "
                                 f"(`{TOOL} workflow next|abort`); approvals come from the user's answers.")
        if is_setup and re.search(r"\bsdlc(\.py)?\s+workflow\s+approve\b", cmd):
            pre_decision("deny", "Approvals come from the user: ask with AskUserQuestion (with the gate token). "
                                 "`sdlc workflow approve` is for a person in their own terminal.")
        if is_setup and re.search(r"\bsdlc(\.py)?\s+workflow\s+(next|start|abort)\b", cmd):
            try:            # close the token count of the step that is about to end
                import usage
                usage.record(sys.modules[__name__], data, "step")
            except Exception as e:
                print(f"sdlc usage: {e}", file=sys.stderr)
        if step_ctx:
            wf, d, step, a = step_ctx
            what = wf.bash_allowed(sys.modules[__name__], step, cmd)
            if what:
                pre_decision("deny", f"{wf.position(d, a)}: {what} is not part of this step. "
                                     f"Finish the step and run `{TOOL} workflow next` first.")
        if is_setup:
            git_guard(cmd, cfg, data.get("cwd"))
        if not cfg["block_env_reads"] or re.search(r"sdlc\.py\s+env\b", cmd):
            return
        hits = [h for h in ENV_TOKEN.findall(cmd) if not is_safe_env(h, cfg)]
        if hits:
            pre_decision("deny", f"Direct shell access to {hits[0]} is blocked so secrets stay out of the "
                                 f"transcript. Use the env-manager skill (`{TOOL} env list|check|diff|set|use`).")
        return

    path = ti.get("file_path") or ti.get("notebook_path")
    if not path:
        return
    r = rel(path)
    if r.startswith(".."):
        return
    if is_env_file(r) and not is_safe_env(r, cfg):
        if tool == "Read" and not cfg["block_env_reads"]:
            return
        pre_decision("deny", f"{r} holds secrets and is managed by the env-manager skill. "
                             f"Use `{TOOL} env list|check|set KEY --file {r}` instead of reading/editing it directly.")
    if is_setup and tool != "Read" and r.startswith(".sdlc/requirements/"):
        new = "\n".join([ti.get("content") or "", ti.get("new_string") or ""]
                       + [e.get("new_string") or "" for e in ti.get("edits") or []])
        if re.search(r"^plan_approved:\s*(true|yes)\b", new, re.M):
            pre_decision("deny", "Plan approval comes from a human (the Jira label or the workflow's approval "
                                 "question), not from editing the requirement. Leave `plan_approved:` as it is.")
    if is_setup and tool != "Read" and r == ".sdlc/state.json":
        pre_decision("deny", "Workflow state is changed only through the engine "
                             f"(`{TOOL} workflow next|abort`); approvals come from the user's answers.")
    if step_ctx and tool != "Read":
        wf, d, step, a = step_ctx
        if wf.path_allowed(sys.modules[__name__], a, step, r):
            allowed = ", ".join(wf.ACTION_TEXT.get(x, x) for x in step.get("allowed", ["read"]))
            pre_decision("deny", f"{wf.position(d, a)}: editing {r} is not part of this step (allowed: {allowed}). "
                                 f"Finish the step and run `{TOOL} workflow next`, or tell the user why this file "
                                 f"must change now.")
    if not is_setup or tool == "Read" or cfg["mode"] == "off" or gmatch(r, cfg["always_allowed"]):
        return

    rid = active_req_id()
    if not rid:
        if cfg["require_active_requirement"]:
            violation(cfg, f"No active requirement, so editing {r} is not allowed yet. Use the requirement-tracking skill: "
                           f"`{TOOL} new \"<title>\"`, fill in scope + acceptance criteria, get the user's OK, "
                           f"then `{TOOL} start REQ-xxx`.")
        return
    req = get_req(rid)
    if req.status != "active":
        violation(cfg, f"{rid} is '{req.status}', not 'active'. Confirm the requirement with the user and run "
                       f"`{TOOL} start {rid}` before changing code.")
        return
    hit = gmatch(r, req.protected)
    if hit:
        pre_decision("deny", f"{r} is protected by {rid} (pattern '{hit}'). Do not change it as part of this "
                             f"requirement; tell the user if you believe it must change.")
    if req.scope and not gmatch(r, req.scope):
        violation(cfg, f"{r} is outside the scope of {rid} ({', '.join(req.scope)}). If the change is genuinely "
                       f"required, add the path to `scope:` in {req.relpath} and justify it under '## Decisions'; "
                       f"otherwise leave the file alone.")


def hook_post(data):
    if not LEGACY and not os.path.isdir(SDLC):
        return
    tool, ti = data.get("tool_name", ""), data.get("tool_input") or {}
    if tool == "AskUserQuestion":
        import workflow as wf
        resp = data.get("tool_response")
        answers = (resp.get("answers") if isinstance(resp, dict) else None) or ti.get("answers") or {}
        got = wf.record_answers(sys.modules[__name__], ti.get("questions"), answers)
        if got:
            msg = "; ".join(f"gate {g}: user answered \"{ans}\"" for g, ans in got)
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                     "additionalContext": f"[sdlc] Recorded {msg}. Run `{TOOL} workflow next`."}}))
        return
    path = ti.get("file_path") or ti.get("notebook_path")
    if not path:
        return
    r = rel(path)
    if r.startswith("..") or r.startswith(".sdlc/changelog/"):
        return
    rid = active_req_id()
    log_event(rid, {"session": data.get("session_id"), "tool": tool, "file": r,
                    "change": summarize_change(tool, ti)})
    owners = [o for o in read_json(REGISTRY, {}).get(r, []) if o != rid]
    if owners:
        msg = (f"[sdlc] {r} was delivered earlier by {', '.join(owners)}. Make sure this edit does not undo that "
               f"work: re-run their scenarios/tests (`{TOOL} scenarios {owners[-1]}`) before finishing.")
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": msg}}))


def other_agent_session(data):
    """A session started as another plugin's agent (e.g. `claude --agent pm:project-manager`): workflow step cards,
    stop checks and the SDLC session context don't apply to it."""
    t = data.get("agent_type") or ""
    return bool(t) and not t.startswith("sdlc:")


def hook_stop(data):
    if not LEGACY and not os.path.isdir(SDLC):
        return
    try:
        import usage
        usage.record(sys.modules[__name__], data, "stop")
    except Exception as e:
        print(f"sdlc usage: {e}", file=sys.stderr)
    if data.get("stop_hook_active") or other_agent_session(data):
        return
    step_block(data)
    rid = active_req_id()
    req = get_req(rid)
    if not req:
        return
    session = data.get("session_id")
    entries = [e for e in read_log(rid) if e.get("session") == session and e.get("file")]
    code = [e for e in entries if not e["file"].startswith(".sdlc/")]
    if not code:
        return
    last = code[-1]["ts"]
    if any(e["file"] == req.relpath and e["ts"] >= last for e in entries):
        return
    lines = [f"Before stopping, update the tracker {req.relpath} for {rid}:",
             "- tick the acceptance criteria you actually completed (and verified);",
             "- add/refresh a '## Handoff' section: what changed (files), what is left, how to verify, known risks."]
    if req.open_acs:
        lines.append("Still open: " + "; ".join(f"{a['id']} {a['text']}" for a in req.open_acs))
    missing = [s["id"] for s in scenario_coverage(rid) if not s["tests"]]
    if missing:
        lines.append(f"Scenarios without a referencing test: {', '.join(missing)}")
    lines.append("If work is incomplete, say so plainly in the Handoff and in your reply - do not claim it is done.")
    print(json.dumps({"decision": "block", "reason": "\n".join(lines)}))


def step_block(data):
    """Block one stop when files were edited during the current step and its exit checks still fail."""
    import workflow as wf
    k = sys.modules[__name__]
    d, step, a = wf.current_step(k)
    if not step or step.get("interactive"):       # interview steps end turns to wait for the user's answers
        return
    session = data.get("session_id")
    entered = next((h["done"] for h in reversed(a["history"]) if "done" in h), a["started"])
    edits = [e for e in read_log() if e.get("session") == session and e.get("file")
             and e.get("ts", "") >= entered]
    if not edits:
        return
    results, _, _, _ = wf.evaluate(k, cheap_only=True)
    missing = [m for ok, m in results if ok is False]
    if not missing:
        return
    print(json.dumps({"decision": "block", "reason": f"{wf.position(d, a)} is not finished: " + "; ".join(missing)
                      + ". Finish it, or tell the user plainly what is left and why you are stopping."}))
    sys.exit(0)


def hook_prompt(data):
    """UserPromptSubmit: remind Claude where it is in the active workflow on every message."""
    if not os.path.isdir(SDLC) or other_agent_session(data):
        return
    import workflow as wf
    k = sys.modules[__name__]
    try:     # how much people type to steer the work: length only, never the text
        d, step, a = wf.current_step(k)
        log_event(wf.req_id(k, a) if a else active_req_id(),
                  {"event": "prompt", "session": data.get("session_id"), "chars": len(data.get("prompt") or ""),
                   "workflow": a["workflow"] if a else None, "step": step["id"] if step else None})
    except Exception as e:
        print(f"sdlc: {e}", file=sys.stderr)
    text = wf.card(k, short=True)
    if text:
        print(text)


def hook_subagent_stop(data):
    if os.path.isdir(SDLC):
        import usage
        usage.record(sys.modules[__name__], data, "subagent")


def hook_session_end(data):
    if os.path.isdir(SDLC):
        import usage
        usage.record(sys.modules[__name__], data, "session_end")


def v1_hooks_present():
    """Hooks copied into the repo by the legacy install.sh (they would run every guard twice)."""
    settings = read_json(os.path.join(ROOT, ".claude", "settings.json"), {})
    return any(".claude/sdlc/sdlc.py" in h.get("command", "")
               for groups in settings.get("hooks", {}).values() for g in groups for h in g.get("hooks", []))


def hook_session(data):
    if other_agent_session(data):
        return
    if not LEGACY:
        if not os.path.isdir(SDLC):
            print("# SDLC plugin\nThis repo has no .sdlc/ folder yet, so it is not set up for the SDLC kit. "
                  "The user can type /sdlc to set it up; until then the kit's guards stay inactive.")
            return
        try:
            with open(STEERING) as f:
                print(f.read().strip() + "\n")
        except OSError:
            pass
        if v1_hooks_present():
            print("WARNING: this repo still has the SDLC kit v1 hooks in .claude/settings.json, so every guard runs "
                  f"twice. Tell the user and suggest `{TOOL} migrate`.\n")
    import workflow as wf
    c = wf.card(sys.modules[__name__])
    if c:
        print("# Active SDLC workflow (resume here)\n" + c + "\n")
    else:
        print("No SDLC workflow is running. The user starts one with /sdlc.\n")
    rid = active_req_id()
    out = ["# SDLC context (from .sdlc)", f"Branch: {current_branch() or '-'}"]
    repos = workspace_repos(config())
    if repos:
        out[1] = ("Workspace (several git repos; paths are relative to this folder; run git inside a repo folder): "
                  + ", ".join(f"{r['path']} [{current_branch(r['abs']) or 'not a git repo'}]" for r in repos))
    if not rid:
        out.append(f"No active requirement. Before editing code, use the requirement-tracking skill to create or start one "
                   f"(`{TOOL} status`, `{TOOL} new`, `{TOOL} start`).")
        print("\n".join(out))
        return
    req = get_req(rid)
    done = len(req.acs) - len(req.open_acs)
    out += [f"Active requirement: {rid} - {req.title} [{req.status}]  (file: {req.relpath})",
            f"Scope: {', '.join(req.scope) or '(not set)'}",
            f"Protected: {', '.join(req.protected) or '-'}",
            f"Acceptance criteria: {done}/{len(req.acs)} done"]
    if req.status == "done":
        out.append(f"{rid} is already done, so code edits are blocked. For new work or rework, create a new "
                   f"requirement (`{TOOL} new`) and branch; check `{TOOL} log {rid}` for what was delivered.")
    out += [f"  - [{'x' if a['done'] else ' '}] {a['id']}: {a['text']}" for a in req.acs]
    scns = scenario_coverage(rid)
    if scns:
        out.append("Scenarios: " + ", ".join(f"{s['id']}{'' if s['tests'] else ' (no test)'}" for s in scns))
    handoff = req.section("Handoff")
    if handoff:
        out += ["Last handoff note:", handoff]
    recent = [e for e in read_log(rid) if e.get("file")][-15:]
    if recent:
        out.append("Recent changes for this requirement (oldest first):")
        out += [f"  {e['ts'][:16]} {e['file']} ({e.get('change', '')})" for e in recent]
    reg = read_json(REGISTRY, {})
    overlap = sorted({f"{f} <- {', '.join(o)}" for f, o in reg.items() if gmatch(f, req.scope) and rid not in o})
    if overlap:
        out.append("Delivered work inside this scope (do not regress):")
        out += [f"  {x}" for x in overlap[:20]]
    print("\n".join(out))


# ------------------------------------------------------------- templates

REQ_TEMPLATE = """---
id: {id}
title: {title}
status: draft            # draft | active | blocked | done
branch: {branch}
created: {date}
scope:                   # globs this requirement may change
{scope}
protected: []            # globs that must NOT change while working on this
depends_on: []
---
## Context
Why this is needed / link to ticket.

## Acceptance criteria
- [ ] AC1: ...
- [ ] AC2: ...

## Out of scope
- ...

## Decisions
<!-- scope changes and design choices, with reasons -->

## Handoff
<!-- updated at the end of every session: what changed, what is left, how to verify -->
"""

REQ_TYPES = {"feature": "feature", "bug": "fix", "hotfix": "hotfix", "refactor": "refactor", "chore": "chore",
             "docs": "docs", "spike": "spike", "release": "chore"}
NO_SCENARIOS = ("spike", "docs", "release")      # types whose work isn't behaviour, so no .feature file

BUG_SECTIONS = """## Reproduction
<!-- exact steps, input data, environment; expected vs actual; the error output -->

## Root cause
<!-- file:line and why it happens; how the fix addresses it -->

"""

FEATURE_TEMPLATE = """@{id}
Feature: {title}

  # One scenario per behaviour. Tag each with a stable id (@S1, @S2...).
  # Reference it from its test as {id}:S1 (or {us}_S1 in a test name).

  @S1
  Scenario: Happy path
    Given ...
    When ...
    Then ...

  @S2
  Scenario: Invalid input is rejected
    Given ...
    When ...
    Then ...
"""


def slugify(s, limit=40):
    slug = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    if len(slug) > limit:
        slug = slug[:limit].rsplit("-", 1)[0]
    return slug


# --------------------------------------------------------------- commands

def need_req(rid):
    rid = rid or active_req_id()
    req = get_req(rid)
    if not req:
        sys.exit(f"No requirement {'found: ' + rid if rid else 'active'}. See `{TOOL} list`.")
    return req


def cmd_init(a):
    for d in (REQ_DIR, SCN_DIR, LOG_DIR):
        os.makedirs(d, exist_ok=True)
    cfgp = os.path.join(SDLC, "config.json")
    if not os.path.exists(cfgp):
        write_json(cfgp, DEFAULT_CONFIG)
    if not os.path.exists(ENV_SCHEMA):
        write_json(ENV_SCHEMA, {"_example_DATABASE_URL": {"required": True, "pattern": "^postgres(ql)?://",
                                                          "profiles": ["*"]}})
    if not os.path.exists(REGISTRY):
        write_json(REGISTRY, {})
    gi = os.path.join(ROOT, ".gitignore")
    existing = open(gi).read().splitlines() if os.path.exists(gi) else []
    want = [".env", ".env.*", "!.env.example", "!.env.*.example", "*.bak", ".sdlc/active", ".sdlc/runs/",
            ".sdlc/usage/cursors.json"]
    if config().get("state_tracking") == "local":
        want += [".sdlc/state.json", ".sdlc/usage/"]
    add = [w for w in want if w not in existing]
    if add:
        with open(gi, "a") as f:
            f.write(("\n" if existing and existing[-1] else "") + "# sdlc-kit\n" + "\n".join(add) + "\n")
    print(f"Initialised {rel(SDLC)}/ in {ROOT}" + (f"; added to .gitignore: {' '.join(add)}" if add else ""))
    if not os.path.exists(os.path.join(ROOT, ".git")) and detect_repos(ROOT):
        user = read_json(cfgp, {})
        ws = user.setdefault("workspace", {}).setdefault("repos", {})
        for path in detect_repos(ROOT):
            ws.setdefault(os.path.basename(path), {"path": path})
        write_json(cfgp, user)
        with open(gi, "a") as f:        # if this folder becomes a git repo (for .sdlc/ history), keep the repos out
            f.write("# workspace repos (each has its own git history)\n" + "\n".join(p + "/" for p in detect_repos(ROOT)) + "\n")
        print(f"Workspace: found git repos {', '.join(detect_repos(ROOT))}. Set each one's primary branch and commands "
              f"with `{TOOL} workspace add NAME PATH --primary main --test-cmd \"...\"`. To keep .sdlc/ history, "
              f"run `git init` in this folder (the repos are already in its .gitignore).")


def cmd_new(a):
    os.makedirs(REQ_DIR, exist_ok=True)
    os.makedirs(SCN_DIR, exist_ok=True)
    nums = [int(re.search(r"\d+", f).group()) for f in os.listdir(REQ_DIR) if re.match(r"REQ-\d+\.md$", f)]
    rid = f"REQ-{max(nums, default=0) + 1:03d}"
    scope = "\n".join(f"  - {s}" for s in (a.scope or ["src/**", "tests/**"]))
    kind = getattr(a, "type", None) or "feature"
    text = REQ_TEMPLATE.format(id=rid, title=a.title, branch=f"{REQ_TYPES[kind]}/{rid}-{slugify(a.title)}",
                               date=dt.date.today().isoformat(), scope=scope)
    text = text.replace("\nstatus:", f"\ntype: {kind}\nstatus:", 1)
    if kind in ("bug", "hotfix"):
        text = text.replace("## Acceptance criteria", BUG_SECTIONS + "## Acceptance criteria", 1)
    with open(req_path(rid), "w") as f:
        f.write(text)
    if kind not in NO_SCENARIOS:
        with open(scenario_file(rid), "w") as f:
            f.write(FEATURE_TEMPLATE.format(id=rid, title=a.title, us=rid.replace("-", "_")))
    log_event(rid, {"event": "created", "title": a.title})
    import workflow as wf
    wf.attach_req(sys.modules[__name__], rid)
    print(f"Created {rel(req_path(rid))}" + ("" if kind in NO_SCENARIOS else f" and {rel(scenario_file(rid))}")
          + " (status: draft)")
    return rid


def cmd_start(a):
    req = need_req(a.req)
    set_meta(req.path, "status", "active")
    with open(ACTIVE, "w") as f:
        f.write(req.id + "\n")
    msg = f"{req.id} is now active"
    if not req.meta.get("owner") and git_user():      # who works on it; a team roster can map the email to a person
        set_meta(req.path, "owner", git_user())
        msg += f", owner {git_user()}"
    if a.branch:
        br = req.meta.get("branch") or f"feature/{req.id}-{slugify(req.title)}"
        cfg = config()
        dirs = [(r["name"], r["abs"]) for r in req_repos(req, cfg)] if workspace_repos(cfg) else [(None, ROOT)]
        if not dirs:
            sys.exit(f"{req.id} doesn't say which repos it touches. Add `repos: [name, ...]` or scope globs that start "
                     f"with a repo folder ({', '.join(r['path'] for r in workspace_repos(cfg))}).")
        done = []
        for name, d in dirs:
            if sh("git", "rev-parse", "--verify", "--quiet", br, cwd=d):
                sh("git", "switch", br, cwd=d)
            elif req.meta.get("type") == "hotfix":      # hotfixes start from production, not the integration branch
                rcfg = repo_cfg(cfg, next((r for r in workspace_repos(cfg) if r["name"] == name), None)) if name else cfg
                sh("git", "switch", "-c", br, rcfg["primary_branch"], cwd=d)
            else:
                sh("git", "switch", "-c", br, cwd=d)
            done.append(f"{name}: {current_branch(d)}" if name else current_branch(d))
        msg += " on branch " + ", ".join(done)
    log_event(req.id, {"event": "started"})
    print(msg)


def cmd_list(a):
    reqs = load_reqs()
    if not reqs:
        print("No requirements yet.")
    act = active_req_id()
    for r in reqs:
        d = len(r.acs) - len(r.open_acs)
        print(f"{'*' if r.id == act else ' '} {r.id:8} {r.status:8} AC {d}/{len(r.acs):<3} {r.title}")


def cmd_status(a):
    req = need_req(a.req)
    print(f"{req.id} - {req.title}\nstatus: {req.status}   branch: {req.meta.get('branch', '-')}   file: {req.relpath}")
    print(f"scope: {', '.join(req.scope) or '-'}\nprotected: {', '.join(req.protected) or '-'}\n")
    print("Acceptance criteria:")
    for ac in req.acs:
        print(f"  [{'x' if ac['done'] else ' '}] {ac['id']}: {ac['text']}")
    scns = scenario_coverage(req.id)
    if scns:
        print("\nScenarios:")
        for s in scns:
            print(f"  {s['id']:4} {'OK ' if s['tests'] else 'NO TEST'} {s['name']}"
                  + (f"  <- {', '.join(s['tests'])}" if s["tests"] else ""))
    log = [e for e in read_log(req.id) if e.get("file")]
    files = sorted({e["file"] for e in log})
    print(f"\nFiles changed under this requirement ({len(files)}):")
    for f in files:
        print(f"  {f}")
    h = req.section("Handoff")
    if h and not h.startswith("<!--"):
        print(f"\nHandoff:\n{h}")


def cmd_check(a):
    req = need_req(a.req)
    with open(req.path) as f:
        text = f.read()
    for ac in a.ac:
        new, n = re.subn(rf"^(\s*-\s+\[)[ ](\]\s+{re.escape(ac)}\b)", rf"\1x\2", text, count=1, flags=re.M)
        if not n:
            sys.exit(f"{ac} not found or already ticked in {req.relpath}")
        text = new
        log_event(req.id, {"event": "ac_checked", "ac": ac})
    with open(req.path, "w") as f:
        f.write(text)
    print(f"Ticked {', '.join(a.ac)} in {req.id}")


def cmd_scenarios(a):
    req = need_req(a.req)
    scns = scenario_coverage(req.id)
    if not scns:
        sys.exit(f"No scenarios in {rel(scenario_file(req.id))}")
    for s in scns:
        print(f"{s['id']:4} {'OK     ' if s['tests'] else 'NO TEST'} {s['name']}"
              + (f"  <- {', '.join(s['tests'])}" if s["tests"] else ""))
    sys.exit(0 if all(s["tests"] for s in scns) else 1)


def cmd_done(a):
    cfg = config()
    req = need_req(a.req)
    problems = [f"open {x['id']}: {x['text']}" for x in req.open_acs]
    untested = [s["id"] for s in scenario_coverage(req.id, cfg) if not s["tests"]]
    if untested and cfg["require_scenario_tests"]:
        problems.append(f"scenarios without a test: {', '.join(untested)}")
    elif untested:
        print(f"note: scenarios verified manually (no automated test): {', '.join(untested)}")
    runs = ([(r["name"], r["abs"], r["test_command"]) for r in req_repos(req, cfg)] if workspace_repos(cfg)
            else [(None, ROOT, cfg["test_command"])])
    for name, d, cmd in runs:
        if cmd and not a.force:
            cmd = cmd.replace("{req}", req.id)
            print(f"Running{' in ' + name if name else ''}: {cmd}")
            if subprocess.run(cmd, shell=True, cwd=d).returncode != 0:
                problems.append(f"test command failed{' in ' + name if name else ''}: {cmd}")
    if problems and not a.force:
        print(f"{req.id} is not done:\n  - " + "\n  - ".join(problems))
        sys.exit(1)
    files = sorted({e["file"] for e in read_log(req.id) if e.get("file") and not e["file"].startswith(".sdlc/")})
    reg = read_json(REGISTRY, {})
    for f in files:
        reg.setdefault(f, [])
        if req.id not in reg[f]:
            reg[f].append(req.id)
    write_json(REGISTRY, reg)
    set_meta(req.path, "status", "done")
    set_meta(req.path, "completed", dt.date.today().isoformat())
    if os.path.exists(ACTIVE) and open(ACTIVE).read().strip() == req.id:
        os.remove(ACTIVE)
    log_event(req.id, {"event": "done", "files": files, "forced": bool(problems)})
    print(f"{req.id} marked done; {len(files)} files registered for regression protection."
          + (" (forced with open items)" if problems else ""))


def cmd_log(a):
    entries = read_log(a.req)
    for e in entries[-a.n:]:
        what = e.get("file") or (f"commit {e['commit']}" if e.get("commit") else e.get("event", ""))
        extra = e.get("change") or e.get("ac") or e.get("title") or e.get("subject") or ""
        print(f"{e['ts'][:19]} {e['req']:9} {e.get('branch', '') or '-':28} {what} {extra}")


def cmd_analyze(a):
    cfg = config()
    base = a.base or cfg["integration_branch"] or cfg["primary_branch"]
    br = current_branch()
    mb = sh("git", "merge-base", base, "HEAD")
    committed = sh("git", "diff", "--name-only", f"{mb}...HEAD").splitlines() if mb else []
    working = [l[3:].split(" -> ")[-1] for l in sh("git", "status", "--porcelain", strip=False).splitlines() if l]
    files = sorted({f.strip('"') for f in committed + working if f and not f.startswith(".sdlc/")})
    reqs, reg = load_reqs(), read_json(REGISTRY, {})
    act = active_req_id()
    print(f"Branch {br} vs {base}" + ("" if mb else " (no merge-base found: only working-tree changes)"))
    print(f"Active requirement: {act or 'none'}\nChanged files: {len(files)}\n")

    untracked, regress = [], []
    for f in files:
        owners = [r.id for r in reqs if r.status != "done" and gmatch(f, r.scope)]
        if not owners and not gmatch(f, cfg["always_allowed"]):
            untracked.append(f)
        done_owners = [o for o in reg.get(f, []) if o != act]
        if done_owners:
            regress.append(f"{f}  <- delivered by {', '.join(done_owners)}")
    print("Changes not covered by any open requirement's scope:" + ("" if untracked else " none"))
    for f in untracked:
        print(f"  ! {f}")
    print("Changes touching already-delivered work (regression risk):" + ("" if regress else " none"))
    for f in regress:
        print(f"  ~ {f}")

    if mb:
        since = [f"--since={cfg['enforce_since']}"] if cfg.get("enforce_since") else []
        bad = [l for l in sh("git", "log", "--no-merges", "--format=%h %s", *since, f"{mb}..HEAD").splitlines()
               if not re.search(ID_RX, l)]
        print("Commits without a REQ id:" + ("" if bad else " none"))
        for l in bad:
            print(f"  ? {l}")

    print("\nOpen requirements:")
    for r in reqs:
        if r.status == "done":
            continue
        scns = scenario_coverage(r.id, cfg)
        print(f"  {'*' if r.id == act else ' '} {r.id} [{r.status}] AC {len(r.acs) - len(r.open_acs)}/{len(r.acs)}, "
              f"scenarios tested {sum(1 for s in scns if s['tests'])}/{len(scns)} - {r.title}")


# env -------------------------------------------------------------------

def env_example_path():
    return os.path.join(ROOT, ".env.example")


def cmd_env(a):
    cfg = config()
    files = env_files(cfg)
    example = parse_env(env_example_path())
    schema = {k: v for k, v in read_json(ENV_SCHEMA, {}).items() if not k.startswith("_")}

    if a.action == "list":
        for fn in files + ([".env.example"] if os.path.exists(env_example_path()) else []):
            print(f"{fn}  (profile: {profile_of(fn)})")
            for k, v in parse_env(os.path.join(ROOT, fn)).items():
                print(f"  {k} = {v if fn.endswith('.example') else mask(v)}")
        if not files:
            print("No .env files found.")
        return

    if a.action in ("check", "diff"):
        problems = 0
        allkeys = set(example) | set(schema)
        envs = {fn: parse_env(os.path.join(ROOT, fn)) for fn in files}
        for d in envs.values():
            allkeys |= set(d)
        if a.action == "diff":
            names = files + [".env.example"]
            print("KEY".ljust(32) + "".join(n[:16].ljust(18) for n in names))
            for k in sorted(allkeys):
                row = [("set" if envs[fn].get(k) else "empty") if k in envs[fn] else "MISSING" for fn in files]
                row.append("yes" if k in example else "MISSING")
                print(k[:31].ljust(32) + "".join(c.ljust(18) for c in row))
            return
        for fn, d in envs.items():
            prof = profile_of(fn)
            for k in sorted(set(example) - set(d)):
                print(f"{fn}: missing {k} (declared in .env.example)")
                problems += 1
            for k in sorted(set(d) - set(example)):
                print(f"{fn}: {k} is not documented in .env.example (run `env sync-example`)")
                problems += 1
            for k, rule in schema.items():
                profs = rule.get("profiles", ["*"])
                if "*" not in profs and prof not in profs:
                    continue
                v = d.get(k)
                if rule.get("required") and not v:
                    print(f"{fn}: required {k} is missing or empty")
                    problems += 1
                elif v and rule.get("pattern") and not re.search(rule["pattern"], v):
                    print(f"{fn}: {k} does not match pattern {rule['pattern']} (value hidden)")
                    problems += 1
        print("env check: OK" if not problems else f"env check: {problems} problem(s)")
        sys.exit(1 if problems else 0)

    if a.action == "sync-example":
        missing = sorted({k for fn in files for k in parse_env(os.path.join(ROOT, fn))} - set(example))
        if missing:
            with open(env_example_path(), "a") as f:
                f.write("".join(f"{k}=\n" for k in missing))
        print(f"Added to .env.example: {', '.join(missing) or 'nothing'}")
        return

    if a.action == "set":
        if not a.key:
            sys.exit("usage: env set KEY [--file .env.staging] [--value V]   (value read from stdin if omitted)")
        target = os.path.join(ROOT, a.file)
        value = a.value if a.value is not None else sys.stdin.readline().rstrip("\n")
        lines = open(target).read().splitlines() if os.path.exists(target) else []
        rx = re.compile(rf"^\s*(export\s+)?{re.escape(a.key)}\s*=")
        line = f"{a.key}={json.dumps(value) if re.search(r'[\s#\"]', value) else value}"
        for i, l in enumerate(lines):
            if rx.match(l):
                lines[i] = line
                break
        else:
            lines.append(line)
        with open(target, "w") as f:
            f.write("\n".join(lines) + "\n")
        if a.key not in example and not a.file.endswith(".example"):
            with open(env_example_path(), "a") as f:
                f.write(f"{a.key}=\n")
        log_event(active_req_id(), {"event": "env_set", "env_file": a.file, "key": a.key})
        print(f"{a.file}: {a.key} {mask(value)}")
        return

    if a.action == "use":
        if not a.key:
            sys.exit("usage: env use PROFILE   (copies .env.PROFILE to .env, backing up .env to .env.bak)")
        src = os.path.join(ROOT, f".env.{a.key}")
        if not os.path.exists(src):
            sys.exit(f"No .env.{a.key}. Available: {', '.join(profile_of(f) for f in files if f != '.env')}")
        dst = os.path.join(ROOT, ".env")
        if os.path.exists(dst):
            shutil.copy2(dst, dst + ".bak")
        shutil.copy2(src, dst)
        log_event(active_req_id(), {"event": "env_use", "profile": a.key})
        print(f".env now = .env.{a.key} ({len(parse_env(dst))} keys); previous saved to .env.bak")


# ============================================================ Jira client

class JiraError(Exception):
    pass


def jira_cfg():
    cfg = config()
    j = dict(cfg["jira"])
    j["base_url"] = (os.environ.get("JIRA_BASE_URL") or j.get("base_url") or "").rstrip("/")
    j["project_key"] = os.environ.get("JIRA_PROJECT") or j.get("project_key") or ""
    return j


def jira_request(method, path, body=None, query=None):
    import base64
    import urllib.error
    import urllib.parse
    import urllib.request
    j = jira_cfg()
    if not j["base_url"]:
        raise JiraError("Jira is not configured: set jira.base_url in .sdlc/config.json (or JIRA_BASE_URL).")
    token, email = os.environ.get("JIRA_API_TOKEN"), os.environ.get("JIRA_EMAIL")
    if not token:
        raise JiraError("JIRA_API_TOKEN is not set in the environment (plus JIRA_EMAIL for Jira Cloud). "
                        "Export them in your shell profile; never commit them.")
    url = f"{j['base_url']}/rest/api/{j['api_version']}/{path.lstrip('/')}"
    if query:
        url += "?" + urllib.parse.urlencode(query)
    auth = ("Basic " + base64.b64encode(f"{email}:{token}".encode()).decode()) if email else f"Bearer {token}"
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": auth, "Accept": "application/json",
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise JiraError(f"Jira {method} {path} -> HTTP {e.code}: {e.read().decode()[:300]}")
    except urllib.error.URLError as e:
        raise JiraError(f"Cannot reach Jira at {j['base_url']}: {e.reason}")


def adf_to_md(node, depth=0):
    """Atlassian Document Format -> markdown-ish text (enough to read tickets reliably)."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    t, kids = node.get("type"), node.get("content", [])
    inner = lambda sep="": sep.join(adf_to_md(k, depth) for k in kids)
    if t == "text":
        txt = node.get("text", "")
        for m in node.get("marks", []):
            if m.get("type") == "code":
                txt = f"`{txt}`"
            elif m.get("type") == "link":
                txt = f"[{txt}]({m.get('attrs', {}).get('href', '')})"
        return txt
    if t == "hardBreak":
        return "\n"
    if t in ("paragraph",):
        return inner() + "\n\n"
    if t == "heading":
        return "#" * node.get("attrs", {}).get("level", 2) + " " + inner() + "\n\n"
    if t in ("bulletList", "orderedList", "taskList"):
        out = []
        for i, item in enumerate(kids, 1):
            mark = "-" if t != "orderedList" else f"{i}."
            if item.get("type") == "taskItem":
                mark = "- [x]" if item.get("attrs", {}).get("state") == "DONE" else "- [ ]"
            body = "".join(adf_to_md(k, depth + 1) for k in item.get("content", [])).strip()
            out.append("  " * depth + f"{mark} {body}")
        return "\n".join(out) + "\n\n"
    if t == "listItem":
        return inner()
    if t == "codeBlock":
        return "```\n" + inner() + "\n```\n\n"
    if t in ("mention",):
        return "@" + node.get("attrs", {}).get("text", "").lstrip("@")
    if t in ("inlineCard", "blockCard"):
        return node.get("attrs", {}).get("url", "")
    if t == "table":
        return "\n".join(" | ".join(adf_to_md(c).strip().replace("\n", " ") for c in row.get("content", []))
                         for row in kids) + "\n\n"
    return inner()


def md_to_adf(text):
    paras = [p for p in text.split("\n")]
    return {"type": "doc", "version": 1, "content": [
        {"type": "paragraph", "content": [{"type": "text", "text": p}] if p.strip() else []} for p in paras]}


def jira_issue(key):
    j = jira_cfg()
    fields = "summary,description,status,issuetype,priority,labels,comment,attachment,subtasks,parent,assignee"
    if j.get("acceptance_criteria_field"):
        fields += "," + j["acceptance_criteria_field"]
    d = jira_request("GET", f"issue/{key}", query={"fields": fields})
    f = d.get("fields", {})
    as_text = (lambda v: adf_to_md(v).strip()) if j["api_version"] == "3" else (lambda v: (v or "").strip())
    ac_raw = f.get(j["acceptance_criteria_field"]) if j.get("acceptance_criteria_field") else None
    return {
        "key": d.get("key", key),
        "url": f"{j['base_url']}/browse/{d.get('key', key)}",
        "summary": f.get("summary", ""),
        "type": (f.get("issuetype") or {}).get("name", "Task"),
        "status": (f.get("status") or {}).get("name", ""),
        "priority": (f.get("priority") or {}).get("name", ""),
        "labels": f.get("labels") or [],
        "description": as_text(f.get("description")),
        "acceptance_field": as_text(ac_raw) if ac_raw else "",
        "comments": [{"author": (c.get("author") or {}).get("displayName", ""), "body": as_text(c.get("body"))}
                     for c in (f.get("comment") or {}).get("comments", [])][-10:],
        "attachments": [a.get("filename") for a in f.get("attachment") or []],
        "parent": ((f.get("parent") or {}).get("key")),
        "assignee": jira_user_id(f.get("assignee")),
    }


def jira_user_id(u):
    """accountId on Jira Cloud, username on Server/Data Center."""
    return (u or {}).get("accountId") or (u or {}).get("name") or (u or {}).get("key") or None


def jira_comment(key, text):
    j = jira_cfg()
    body = {"body": md_to_adf(text)} if j["api_version"] == "3" else {"body": text}
    jira_request("POST", f"issue/{key}/comment", body)


def jira_transition(key, target):
    if not target:
        return False
    ts = jira_request("GET", f"issue/{key}/transitions").get("transitions", [])
    t = next((t for t in ts if t.get("name", "").lower() == target.lower()
              or (t.get("to") or {}).get("name", "").lower() == target.lower()), None)
    if not t:
        print(f"note: no Jira transition to '{target}' from the current status "
              f"(available: {', '.join(x.get('name', '') for x in ts) or 'none'})", file=sys.stderr)
        return False
    jira_request("POST", f"issue/{key}/transitions", {"transition": {"id": t["id"]}})
    return True


def jira_search(jql, limit=10):
    q = {"jql": jql, "fields": "summary,status,priority,labels,issuetype,assignee", "maxResults": limit}
    try:
        d = jira_request("GET", "search/jql", query=q)
    except JiraError:
        d = jira_request("GET", "search", query=q)
    return [{"key": i["key"], "summary": i["fields"].get("summary", ""),
             "priority": (i["fields"].get("priority") or {}).get("name", ""),
             "type": (i["fields"].get("issuetype") or {}).get("name", ""),
             "status": (i["fields"].get("status") or {}).get("name", ""),
             "labels": i["fields"].get("labels") or [],
             "assignee": jira_user_id(i["fields"].get("assignee"))} for i in d.get("issues", [])]


def extract_acs(ticket):
    """Find acceptance criteria in a dedicated field or an 'Acceptance criteria' section / Given-When-Then."""
    src = ticket.get("acceptance_field") or ""
    if not src:
        m = re.search(r"(?ims)^#*\s*\**\s*(acceptance criteria|acceptance|definition of done|AC)\b[^\n]*\n(.*?)(?=^#{1,6}\s|\Z)",
                      ticket.get("description", ""))
        src = m.group(2) if m else ""
    items = [re.sub(r"^\s*(?:[-*]|\d+[.)]|- \[[ xX]\])\s*", "", l).strip()
             for l in src.splitlines() if re.match(r"^\s*(?:[-*]|\d+[.)])\s+\S", l)]
    return [re.sub(r"^AC\d+\s*[:\-]\s*", "", i) for i in items if len(i) > 3]


# ============================================================ setup templates

PR_TEMPLATE = """## Ticket
<!-- e.g. [AS-123](https://yourcompany.atlassian.net/browse/AS-123) -->

## What & why
<!-- 2-4 lines: the problem and the approach -->

## Acceptance criteria
<!-- copy from the ticket / .sdlc requirement; tick what this PR delivers -->
- [ ] AC1:

## How it was verified
- [ ] Unit/integration tests added or updated (scenario ids referenced, e.g. `AS-123:S1`)
{check_lines}- [ ] Manually checked (screenshots / recording below for UI changes)

## Risk & impact
- Risk tier: <!-- low / medium / high (payments, auth, invoices, schema, emails) -->
- Touches previously delivered work: <!-- list requirement ids or "none" -->
- Database changes: <!-- migration / prisma db push needed? -->
- New env vars: <!-- added to .env.example + .sdlc/env.schema.json? -->

## Rollback
<!-- how to undo safely (revert PR, feature flag, data fix) -->

## Screenshots
"""

WORKFLOW_DOC = """# Engineering workflow

Generated by `sdlc setup` - edit `.sdlc/config.json` and re-run to change the standards.

## Branches
| Branch | Purpose | Rules |
|---|---|---|
| `{primary}` | Production. Always deployable. | Protected. PR-only, CI green, 1 approval, squash merge. No direct pushes. |
{integration_row}| `feature/<TICKET>-<slug>` | New functionality | Branch from `{base}`, PR back into `{base}`. Short-lived (days, not weeks). |
| `fix/<TICKET>-<slug>` | Bug fix | Same as feature. |
| `hotfix/<TICKET>-<slug>` | Urgent production fix | Branch from `{primary}`, PR into `{primary}`, then merge `{primary}` into any open campaign branches. |
| `chore/<TICKET>-<slug>`, `refactor/...`, `docs/...` | Maintenance | Same as feature. |
| `campaign/<name>` | Long-running, time-boxed variant (e.g. a pre-order launch) | Contains **only** campaign-specific changes. Generic fixes go to `{primary}` first on their own branch, then `{primary}` is merged **into** the campaign - never the other way round. |

Examples: `feature/AS-123-guest-checkout`, `fix/AS-140-phone-validation`, `campaign/spring-sale`.
Slugs: lowercase, hyphens, max ~40 chars. One ticket per branch.

## Commits
Conventional Commits with the ticket id: `type(scope): TICKET summary`

    feat(cart): AS-123 support multi-quantity checkout
    fix(auth): AS-140 block suspended users at OTP request

Types: feat, fix, chore, refactor, docs, test, perf, style, ci, build, revert.

## Pull requests
- Title: `TICKET: Short summary` (e.g. `AS-123: Support multi-quantity checkout`).
- Use the PR template; every acceptance criterion is either ticked or explained.
- CI must pass: {checks}.
- Squash-merge, delete the branch. Jira moves to Done on merge (Jira <-> GitHub integration).

## Definition of Ready (before work starts)
A ticket is ready when it has: a clear summary, testable acceptance criteria, and any designs/links attached.
Label it `ai-ready` to let the autopilot pick it up.

## Definition of Done
All acceptance criteria met and verified, scenarios have tests, CI green, PR approved and merged,
`.env.example` / schema / migrations updated if needed, requirement handoff written.

## Automation & human gates
`/sdlc:pick TICKET` runs the autopilot: ticket -> requirement -> branch -> tests + code -> PR.
A human is always required to: write/clarify the ticket, approve plans for **high-risk** work
(payments, auth, invoices, schema, emails, dependencies), review and merge the PR, handle secrets and deploys.
"""

CI_NODE = """name: CI
on:
  pull_request:
  push:
    branches: [{primary}]
jobs:
  verify:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
          cache: npm
      - run: npm ci
{steps}      - name: PR title references a ticket
        if: github.event_name == 'pull_request'
        run: |
          echo "${{{{ github.event.pull_request.title }}}}" | grep -Eq '{id_rx}' || (echo "PR title must start with a ticket id, e.g. AS-123: ..." && exit 1)
"""


CI_PYTHON = """name: CI
on:
  pull_request:
  push:
    branches: [{primary}]
jobs:
  verify:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: if [ -f requirements.txt ]; then pip install -r requirements.txt; fi
{steps}      - name: PR title references a ticket
        if: github.event_name == 'pull_request'
        run: |
          echo "${{{{ github.event.pull_request.title }}}}" | grep -Eq '{id_rx}' || (echo "PR title must start with a ticket id, e.g. AS-123: ..." && exit 1)
"""


def write_if(path, content, force, base=None):
    full = os.path.join(base or ROOT, path)
    if os.path.exists(full) and not force:
        return f"kept existing {path}"
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as f:
        f.write(content)
    return f"wrote {path}"


def cmd_setup(a):
    cmd_init(a)
    if getattr(a, "state_tracking", None):
        cp = os.path.join(SDLC, "config.json")
        c = read_json(cp, {})
        c["state_tracking"] = a.state_tracking
        write_json(cp, c)
        cmd_init(a)          # adds the gitignore entries for local tracking
    p = os.path.join(SDLC, "config.json")
    top = read_json(p, {})
    repo = None
    if getattr(a, "repo", None):
        repo = next((r for r in workspace_repos(config()) if r["name"] == a.repo), None)
        if not repo:
            sys.exit(f"unknown repo '{a.repo}' (see `{TOOL} workspace list`)")
    base_dir = repo["abs"] if repo else ROOT
    # in a workspace, branch and command settings belong to the repo entry; Jira stays project-wide
    user = top["workspace"]["repos"][a.repo] if repo else top
    detected = {}
    pkg = read_json(os.path.join(base_dir, "package.json"), {})
    scripts = pkg.get("scripts", {})
    if "test" in scripts and "no test specified" not in scripts["test"]:
        detected["test_command"] = "npm test"
    if "build" in scripts:
        detected["build_command"] = "npm run build"
    if "lint" in scripts:
        detected["lint_command"] = "npm run lint"
    if not a.primary:
        remote_head = sh("git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD", cwd=base_dir).replace("origin/", "")
        detected["primary_branch"] = remote_head or user.get("primary_branch") or "main"
    for k, v in detected.items():
        if not user.get(k):
            user[k] = v
    for k in ("primary", "integration", "test_cmd", "build_cmd", "lint_cmd"):
        v = getattr(a, k)
        if v is not None:
            user[{"primary": "primary_branch", "integration": "integration_branch", "test_cmd": "test_command",
                  "build_cmd": "build_command", "lint_cmd": "lint_command"}[k]] = v
    jira = top.get("jira", {})
    if a.jira_url:
        jira["base_url"] = a.jira_url.rstrip("/")
    if a.jira_project:
        jira["project_key"] = a.jira_project
    if a.jira_server:
        jira["api_version"] = "2"
    if jira:
        top["jira"] = jira
    write_json(p, top)
    cfg = repo_cfg(config(), next((r for r in workspace_repos(config()) if r["name"] == a.repo), None)) if repo else config()
    primary, integ = cfg["primary_branch"], cfg["integration_branch"]
    base = integ or primary
    cfg["protected_branches"] = sorted(set(cfg["protected_branches"]) | {primary} | ({integ} if integ else set()))
    user["protected_branches"] = cfg["protected_branches"]
    write_json(p, top)
    checks = [c for c in (cfg["test_command"], cfg["lint_command"], cfg["build_command"]) if c]
    key = (top.get("jira") or {}).get("project_key") or cfg["jira"].get("project_key") or "ABC"
    site = (cfg["jira"].get("base_url") or "https://yourcompany.atlassian.net").rstrip("/")
    examples = lambda t: t.replace("https://yourcompany.atlassian.net", site).replace("AS-", f"{key}-")
    pr = examples(PR_TEMPLATE.replace("{check_lines}", "".join(f"- [ ] `{c}` passes\n" for c in checks)
                                      or "- [ ] the checks pass\n"))
    integration_row = (f"| `{integ}` | Integration / staging | Protected. Features merge here first; "
                       f"`{integ}` -> `{primary}` via release PR. |\n") if integ else ""
    doc = examples(WORKFLOW_DOC.format(primary=primary, base=base, integration_row=integration_row,
                                       checks=", ".join(f"`{c}`" for c in checks) or "(configure test/build commands)"))
    results = [write_if(".github/pull_request_template.md", pr, a.force, base_dir),
               write_if("docs/WORKFLOW.md", doc, a.force, base_dir)]
    is_py = any(os.path.exists(os.path.join(base_dir, f)) for f in ("pyproject.toml", "requirements.txt", "setup.py"))
    if (pkg or is_py) and not a.no_ci:
        steps = "".join(f"      - run: {c}\n" for c in checks)
        tpl = CI_NODE if pkg else CI_PYTHON
        results.append(write_if(".github/workflows/ci.yml",
                                examples(tpl.format(primary=primary, steps=steps, id_rx="^[A-Z][A-Z0-9]+-[0-9]+")),
                                a.force, base_dir))
    print(f"Project standards{' for ' + a.repo if repo else ''}:")
    print(f"  primary branch      : {primary}" + (f"   integration: {integ}" if integ else ""))
    print(f"  protected           : {', '.join(cfg['protected_branches'])}")
    print(f"  work branches       : <type>/<TICKET>-<slug>  (types: {', '.join(sorted(set(cfg['branch_types'].values())))})")
    print(f"  commits             : type(scope): TICKET summary")
    print(f"  checks              : {', '.join(checks) or 'none configured'}")
    print(f"  jira                : {cfg['jira']['base_url'] or '(not configured)'} {cfg['jira']['project_key']}")
    for r in results:
        print("  " + r)
    print(f"\nEnable branch protection on GitHub (needs repo admin) - run yourself:\n"
          f"  gh api -X PUT repos/{{owner}}/{{repo}}/branches/{primary}/protection --input .github/branch-protection.json")
    write_if(".github/branch-protection.json", json.dumps({
        "required_status_checks": {"strict": True, "contexts": ["verify"]},
        "enforce_admins": False,
        "required_pull_request_reviews": {"required_approving_review_count": 1, "dismiss_stale_reviews": True},
        "restrictions": None, "allow_force_pushes": False, "allow_deletions": False}, indent=2) + "\n", a.force, base_dir)


# ============================================================ release

REL_DIR = os.path.join(SDLC, "releases")
VERSION_FILES = ("package.json", "pyproject.toml", "VERSION")
SECTIONS = (("breaking", "Breaking changes"), ("feature", "Features"), ("fix", "Fixes"), ("other", "Other changes"))


def current_version():
    pkg = read_json(os.path.join(ROOT, "package.json"), {})
    if pkg.get("version"):
        return pkg["version"]
    for name, rx in (("pyproject.toml", r'^version\s*=\s*"([^"]+)"'), ("VERSION", r"^\s*(\S+)")):
        p = os.path.join(ROOT, name)
        if os.path.exists(p):
            m = re.search(rx, open(p).read(), re.M)
            if m:
                return m.group(1)
    tag = sh("git", "describe", "--tags", "--abbrev=0")
    return tag.lstrip("v") or "0.0.0"


def bump(version, kind):
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", version)
    major, minor, patch = (int(x) for x in m.groups()) if m else (0, 0, 0)
    if kind == "major" and major > 0:
        return f"{major + 1}.0.0"
    if kind in ("major", "minor"):
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def commit_kind(subject, req):
    if re.match(r"^\w+(\([^)]*\))?!:", subject) or "BREAKING CHANGE" in subject:
        return "breaking"
    rtype = (req.meta.get("type") or req.meta.get("ticket_type") or "").lower() if req else ""
    if subject.startswith("feat") or rtype in ("feature", "story"):
        return "feature"
    if re.match(r"^(fix|hotfix)\b", subject) or rtype in ("bug", "hotfix"):
        return "fix"
    return "other"


def cmd_release(a):
    cfg = config()
    if workspace_repos(cfg):
        sys.exit("Releases run per repository: open Claude Code in the repo you are releasing.")
    os.makedirs(REL_DIR, exist_ok=True)
    base = cfg["integration_branch"] or cfg["primary_branch"]
    if a.action == "collect":
        since = a.since or sh("git", "describe", "--tags", "--abbrev=0", base)
        rng = f"{since}..{base}" if since else base
        lines = sh("git", "log", "--no-merges", "--format=%h%x09%s", rng).splitlines()
        items, seen = [], set()
        for line in lines:
            sha, subject = line.split("\t", 1)
            m = re.search(ID_RX, subject)
            rid = m.group(0) if m else None
            req = get_req(rid)
            kind = commit_kind(subject, req)
            if rid and rid in seen:
                if kind == "breaking":
                    next(i for i in items if i["id"] == rid)["kind"] = "breaking"
                continue
            seen.add(rid)
            items.append({"id": rid, "title": req.title if req else subject, "kind": kind, "commit": sha,
                          "subject": subject, "tracked": bool(req)})
        kinds = {i["kind"] for i in items}
        level = "major" if "breaking" in kinds else "minor" if "feature" in kinds else "patch"
        cur = current_version()
        data = {"since": since or None, "base": base, "current": cur, "suggested": bump(cur, level), "level": level,
                "items": items, "collected": now()}
        write_json(os.path.join(REL_DIR, "next.json"), data)
        notes = [f"## v{data['suggested']} ({dt.date.today().isoformat()})", "", "### Summary",
                 "TODO: two or three sentences for readers: what this release changes for them.", ""]
        for key, head in SECTIONS:
            group = [i for i in items if i["kind"] == key]
            if group:
                notes.append(f"### {head}")
                notes += [f"- {i['title']}" + (f" ({i['id']})" if i["id"] else "") for i in group]
                notes.append("")
        with open(os.path.join(REL_DIR, "next.md"), "w") as f:
            f.write("\n".join(notes))
        untracked = [i for i in items if not i["tracked"]]
        print(f"Release from {base} since {since or 'the first commit'}: {len(items)} change(s), current version {cur}, "
              f"suggested {data['suggested']} ({level}).")
        for key, head in SECTIONS:
            for i in items:
                if i["kind"] == key:
                    print(f"  {head[:8]:8} {i['id'] or i['commit']:10} {i['title'][:80]}")
        if untracked:
            print(f"{len(untracked)} commit(s) have no requirement; check them before release.")
        print(f"Draft notes: {rel(os.path.join(REL_DIR, 'next.md'))}")
    else:   # prepare VERSION
        version = (a.version or "").lstrip("v")
        if not re.match(r"^\d+\.\d+\.\d+([-+].+)?$", version):
            sys.exit("usage: sdlc release prepare X.Y.Z")
        notes_p, data_p = os.path.join(REL_DIR, "next.md"), os.path.join(REL_DIR, "next.json")
        if not os.path.exists(notes_p):
            sys.exit(f"No draft notes. Run `{TOOL} release collect` first.")
        notes = open(notes_p).read()
        if re.search(r"^\s*TODO\b", notes, re.M):
            sys.exit(f"{rel(notes_p)} still has TODO lines; finish the notes first.")
        notes = re.sub(r"^## v\S+", f"## v{version}", notes, count=1, flags=re.M)
        files = [f for f in VERSION_FILES if os.path.exists(os.path.join(ROOT, f))]
        import argparse
        lock = ["package-lock.json"] if os.path.exists(os.path.join(ROOT, "package-lock.json")) else []
        rid = cmd_new(argparse.Namespace(title=f"Release v{version}", scope=["CHANGELOG.md"] + files + lock,
                                         type="release"))
        data = read_json(data_p, {})
        req = get_req(rid)
        text = open(req.path).read()
        text = text.replace("Why this is needed / link to ticket.",
                            f"Release v{version} from `{base}` (previous: {data.get('current', '?')}). Includes: "
                            + (", ".join(i["id"] for i in data.get("items", []) if i["id"]) or "see notes") + ".")
        text = text.replace("- [ ] AC1: ...", f"- [ ] AC1: CHANGELOG.md starts with the v{version} notes")
        text = text.replace("- [ ] AC2: ...", f"- [ ] AC2: the version is {version} in {', '.join(files) or 'the tag only'}")
        with open(req.path, "w") as f:
            f.write(text)
        cmd_start(argparse.Namespace(req=rid, branch=True))
        for name in files:
            p = os.path.join(ROOT, name)
            t = open(p).read()
            if name == "package.json":
                t = re.sub(r'("version"\s*:\s*")[^"]*(")', rf"\g<1>{version}\g<2>", t, count=1)
            elif name == "pyproject.toml":
                t = re.sub(r'^(version\s*=\s*")[^"]*(")', rf"\g<1>{version}\g<2>", t, count=1, flags=re.M)
            else:
                t = version + "\n"
            with open(p, "w") as f:
                f.write(t)
        cl = os.path.join(ROOT, "CHANGELOG.md")
        old = open(cl).read() if os.path.exists(cl) else "# Changelog\n"
        head, _, rest = old.partition("\n## ")
        with open(cl, "w") as f:
            f.write(head.rstrip() + "\n\n" + notes.strip() + "\n" + ("\n## " + rest if rest else ""))
        os.replace(notes_p, os.path.join(REL_DIR, f"v{version}.md"))
        if os.path.exists(data_p):
            os.replace(data_p, os.path.join(REL_DIR, f"v{version}.json"))
        print(f"Prepared v{version} as {rid} on {current_branch()}: CHANGELOG.md" + "".join(f", {f}" for f in files)
              + f". Review, then commit: `git commit -am \"chore(release): {rid} v{version}\"`."
              + (" package-lock.json also carries the version: run `npm install --package-lock-only`." if
                 os.path.exists(os.path.join(ROOT, "package-lock.json")) else ""))
        print(f"After the PR is merged a human tags it: git tag -a v{version} -m \"v{version}\" && git push origin v{version}")


# ============================================================ autopilot

def branch_name(cfg, ticket_type, key, title):
    t = cfg["branch_types"].get(ticket_type, "feature")
    return f"{t}/{key}-{slugify(title)}"


def risk_tier(paths, cfg):
    ap = cfg["autopilot"]
    hits = {"high": sorted({p for p in paths if gmatch(p, ap["risk_high"])}),
            "medium": sorted({p for p in paths if gmatch(p, ap["risk_medium"])})}
    tier = "high" if hits["high"] else "medium" if hits["medium"] else "low"
    return tier, hits


def scope_paths(req):
    """Expand scope globs to existing files (plus the globs themselves, so new files still count)."""
    files = set(req.scope)
    for dirpath, dirs, fns in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fn in fns:
            r = rel(os.path.join(dirpath, fn))
            if gmatch(r, req.scope):
                files.add(r)
    return files


def changed_files(cfg, repo=None):
    """Files changed on the work branch (committed + working tree), relative to ROOT.
    In a workspace without `repo`, the union over all repos, prefixed with each repo's folder."""
    if repo is None and workspace_repos(cfg):
        return sorted(f for r in workspace_repos(cfg) for f in changed_files(cfg, r))
    rcfg, d = repo_cfg(cfg, repo), (repo["abs"] if repo else ROOT)
    prefix = repo["path"] + "/" if repo else ""
    base = rcfg["integration_branch"] or rcfg["primary_branch"]
    mb = sh("git", "merge-base", f"origin/{base}", "HEAD", cwd=d) or sh("git", "merge-base", base, "HEAD", cwd=d)
    files = sh("git", "diff", "--name-only", f"{mb}...HEAD", cwd=d).splitlines() if mb else []
    files += [l[3:].split(" -> ")[-1] for l in sh("git", "status", "--porcelain", "-uall", strip=False, cwd=d).splitlines() if l]
    return sorted({prefix + f.strip('"') for f in files if f and not f.startswith(".sdlc/")})


def workflow_approved(rid):
    """True if the user approved a gate in a workflow run on this requirement (an answer, not a rule)."""
    st = read_json(os.path.join(SDLC, "state.json"), {})
    for run in ([st.get("active")] if st.get("active") else []) + st.get("finished", []):
        if run.get("req") != rid:
            continue
        for gates in (run.get("approvals") or {}).values():
            if any((g or {}).get("approved") and not g.get("auto") for g in gates.values()):
                return True
    return False


def plan_approved(req, cfg):
    if req.meta.get("plan_approved") in ("true", "yes") or workflow_approved(req.id):
        return True
    try:
        return cfg["jira"]["plan_approved_label"] in jira_issue(req.id).get("labels", [])
    except JiraError:
        return False


TICKET_REQ = """---
id: {key}
title: {title}
status: draft            # draft | active | blocked | in-review | done
branch: {branch}
created: {date}
source: jira
ticket: {url}
ticket_type: {type}
priority: {priority}
risk: unknown            # set by `sdlc risk`
plan_approved: false     # high-risk work needs the Jira label `{label}` (or a human setting this to true)
scope:                   # filled in by the agent after reading the code
protected: []
depends_on: []
---
## Context
{description}

### Ticket comments
{comments}

### Attachments
{attachments}

## Acceptance criteria
{acs}

## Out of scope
- Anything not required by the acceptance criteria above.

## Decisions
<!-- scope changes and design choices, with reasons -->

## Handoff
<!-- updated at the end of every session: what changed, what is left, how to verify -->
"""


def cmd_pick(a):
    cfg = config()
    key = a.ticket.upper()
    if a.offline:
        ticket = read_json(a.offline, None) or sys.exit(f"cannot read {a.offline}")
    else:
        try:
            ticket = jira_issue(key)
        except JiraError as e:
            sys.exit(f"PICK FAILED: {e}")
    os.makedirs(REQ_DIR, exist_ok=True)
    os.makedirs(SCN_DIR, exist_ok=True)
    path = req_path(key)
    acs = extract_acs(ticket)
    resumed = os.path.exists(path)
    branch = branch_name(cfg, ticket.get("type", "Task"), key, ticket.get("summary", key))
    if not resumed:
        with open(path, "w") as f:
            f.write(TICKET_REQ.format(
                key=key, title=ticket.get("summary", "").replace("\n", " "), branch=branch,
                date=dt.date.today().isoformat(), url=ticket.get("url", ""), type=ticket.get("type", ""),
                priority=ticket.get("priority", ""), label=cfg["jira"]["plan_approved_label"],
                description=ticket.get("description") or "_(empty description)_",
                comments="\n".join(f"- **{c['author']}**: {c['body'][:500]}" for c in ticket.get("comments", [])) or "- none",
                attachments="\n".join(f"- {x}" for x in ticket.get("attachments", [])) or "- none",
                acs="\n".join(f"- [ ] AC{i}: {t}" for i, t in enumerate(acs, 1)) or "- [ ] AC1: TODO (ticket has no acceptance criteria)"))
        with open(scenario_file(key), "w") as f:
            f.write(FEATURE_TEMPLATE.format(id=key, title=ticket.get("summary", ""), us=key.replace("-", "_")))
        log_event(key, {"event": "picked", "title": ticket.get("summary", ""), "acs_found": len(acs)})
        owner = ticket.get("assignee") or git_user()     # Jira assignee id, else whoever picked it
        if owner:
            set_meta(path, "owner", owner)
    req = get_req(key)
    branch = req.meta.get("branch") or branch

    # readiness
    problems = []
    if len(acs) < cfg["autopilot"]["min_acceptance_criteria"] and not resumed:
        problems.append("no acceptance criteria found in the ticket")
    if len((ticket.get("description") or "").strip()) < 30 and not acs:
        problems.append("description is too thin to act on")
    ready = not problems

    # git: work branch from the latest base (only for tickets that are ready)
    base = cfg["integration_branch"] or cfg["primary_branch"]
    git_msg = "" if ready else "skipped - ticket not ready"
    if ready and workspace_repos(cfg):
        git_msg = "workspace: branches are created in each touched repo by `sdlc start <ID> --branch` after planning"
    elif ready and not a.no_git and sh("git", "rev-parse", "--git-dir"):
        if sh("git", "status", "--porcelain", "--untracked-files=no"):
            git_msg = "working tree has uncommitted changes - branch NOT switched; commit or stash first"
        else:
            sh("git", "fetch", "-q", "origin", base)
            if sh("git", "rev-parse", "--verify", "--quiet", branch):
                sh("git", "switch", "-q", branch)
            else:
                start = f"origin/{base}" if sh("git", "rev-parse", "--verify", "--quiet", f"origin/{base}") else base
                sh("git", "switch", "-q", "-c", branch, start)
            git_msg = f"on branch {current_branch()} (from {base})"
    with open(ACTIVE, "w") as f:
        f.write(key + "\n")

    if not a.offline and not resumed:
        try:
            if ready:
                jira_transition(key, cfg["jira"]["statuses"].get("start"))
            jira_comment(key, f"🤖 Picked up by the Claude Code autopilot.\nBranch: {branch}\n"
                              + ("Next: analysing the code and drafting a plan." if ready else
                                 "Waiting for clarification: " + "; ".join(problems)))
        except JiraError as e:
            print(f"warning: {e}", file=sys.stderr)

    import workflow as wf
    wf.attach_req(sys.modules[__name__], key)
    print(f"TICKET   {key}: {ticket.get('summary', '')}  [{ticket.get('type', '')}, {ticket.get('priority', '')}]")
    print(f"REQ      {req.relpath} ({'resumed' if resumed else 'created'}), status {req.status}, risk {req.meta.get('risk', 'unknown')}")
    print(f"GIT      {git_msg or 'skipped'}")
    print(f"ACS      {len(req.acs)} ({len(req.open_acs)} open)")
    print(f"READY    {'yes' if ready else 'NO - ' + '; '.join(problems)}")
    if resumed:
        print(f"PLAN     approved={plan_approved(req, cfg)}")
    print("NEXT     " + ("follow the planning-and-risk skill: explore code, fill scope + scenarios, then "
                         f"`{TOOL} risk {key}`" if ready else
                         f"draft acceptance criteria, then `{TOOL} escalate {key} \"<questions>\"` and stop"))
    sys.exit(0 if ready else 2)


def cmd_risk(a):
    cfg = config()
    req = need_req(a.req)
    if not req.scope:
        sys.exit(f"{req.id} has no scope yet - fill `scope:` first.")
    tier, hits = risk_tier(scope_paths(req) | set(changed_files(cfg)), cfg)
    set_meta(req.path, "risk", tier)
    needs = tier in cfg["autopilot"]["plan_approval_for"]
    approved = plan_approved(req, cfg) if needs else True
    log_event(req.id, {"event": "risk", "tier": tier, "approved": approved})
    print(f"RISK     {tier}")
    for t in ("high", "medium"):
        if hits[t]:
            print(f"  {t:6} {', '.join(hits[t][:12])}{' ...' if len(hits[t]) > 12 else ''}")
    if needs and not approved:
        print(f"GATE     plan approval required - run `{TOOL} escalate {req.id} --plan` and stop. A human approves by "
              f"adding the Jira label '{cfg['jira']['plan_approved_label']}', then re-runs {PICK} {req.id}.")
        sys.exit(3)
    print(f"GATE     clear - `{TOOL} start {req.id}` and implement")


def cmd_escalate(a):
    cfg = config()
    req = need_req(a.req)
    lines = [f"🤖 Autopilot needs a human for {req.id}."]
    if a.plan:
        lines += ["", "Plan for approval (risk: " + req.meta.get("risk", "?") + "):",
                  "Acceptance criteria:"] + [f"- {x['id']}: {x['text']}" for x in req.acs]
        lines += ["", "Files in scope:"] + [f"- {g}" for g in req.scope]
        scns = parse_scenarios(req.id)
        if scns:
            lines += ["", "Scenarios:"] + [f"- {s['id']}: {s['name']}" for s in scns]
        lines += ["", f"To approve: add the label '{cfg['jira']['plan_approved_label']}' and re-run {PICK} {req.id}. "
                      "To change the plan: comment here."]
    if a.message:
        lines += ["", a.message]
    text = "\n".join(lines)
    set_meta(req.path, "status", "blocked")
    log_event(req.id, {"event": "escalated", "plan": bool(a.plan), "message": a.message})
    if a.offline:
        print(text)
    else:
        try:
            jira_comment(req.id, text)
            jira_transition(req.id, cfg["jira"]["statuses"].get("blocked"))
        except JiraError as e:
            print(f"warning: could not post to Jira ({e}); message was:\n{text}", file=sys.stderr)
    print(f"ESCALATED {req.id}: status=blocked. Stop working on this ticket now and report to the user.")
    sys.exit(3)


def pr_body(req, cfg, tier, verify, files=None, siblings=None):
    acs = "\n".join(f"- [{'x' if x['done'] else ' '}] {x['id']}: {x['text']}" for x in req.acs)
    scns = scenario_coverage(req.id, cfg)
    scn = "\n".join(f"- {s['id']} {s['name']} -> {', '.join(s['tests']) or 'manual'}" for s in scns) or "- none"
    reg = read_json(REGISTRY, {})
    files = changed_files(cfg) if files is None else files
    prior = sorted({o for f in files for o in reg.get(f, []) if o != req.id})
    envs = [f for f in files if f.endswith(".env.example") or f.endswith("env.schema.json")]
    db = [f for f in files if f.startswith("prisma/")]
    scope = "\n".join(f"- `{g}`" for g in req.scope) or "- (not set)"
    import testcases
    tcs = testcases.table(sys.modules[__name__], req) or "- none written"
    return f"""## Ticket
[{req.id}]({req.meta.get('ticket', '')}) - {req.title}

## What & why
{re.split(r"(?m)^###", req.section('Context'))[0].strip()[:1200]}

## Acceptance criteria
{acs}

## Scope
{scope}

## Test cases
{tcs}

## How it was verified
{verify}

Scenarios -> tests:
{scn}

## Risk & impact
- Risk tier: **{tier}**{' (plan approved in Jira)' if tier == 'high' else ''}
- Touches previously delivered work: {', '.join(prior) or 'none'}
- Database changes: {', '.join(db) or 'none'}
- Env changes: {', '.join(envs) or 'none'}

## Handoff
{req.section('Handoff')[:1500]}
{siblings or ''}
---
🤖 Opened by the Claude Code autopilot. A human must review and merge.
"""


def commit_tracker(rid, what):
    """Commit .sdlc/ bookkeeping (changelog, status, registry) on the work branch (the workspace repo, if any)."""
    if not sh("git", "rev-parse", "--git-dir"):
        return
    sh("git", "add", "--", ".sdlc")
    if sh("git", "diff", "--cached", "--name-only"):
        sh("git", "commit", "-q", "-m", f"chore(sdlc): {rid} {what}")


def pr_base(req, rcfg):
    """Hotfixes and releases go to the production branch; everything else to the integration branch if there is one."""
    if req.meta.get("type") in ("hotfix", "release"):
        return rcfg["primary_branch"]
    return rcfg["integration_branch"] or rcfg["primary_branch"]


def ship_targets(req, cfg):
    """(name, dir, repo cfg, files) per repo to ship. Single repo: one target with name None."""
    if not workspace_repos(cfg):
        return [(None, ROOT, cfg, changed_files(cfg))]
    out = []
    for r in workspace_repos(cfg):
        files = changed_files(cfg, r)
        if files or r in req_repos(req, cfg):
            out.append((r["name"], r["abs"], repo_cfg(cfg, r), files))
    return out


def cmd_ship(a):
    cfg = config()
    req = need_req(a.req)
    problems = [f"open {x['id']}: {x['text']}" for x in req.open_acs]
    untested = [s["id"] for s in scenario_coverage(req.id, cfg) if not s["tests"]]
    if untested and cfg["require_scenario_tests"]:
        problems.append(f"scenarios without a test: {', '.join(untested)}")
    import testcases
    if testcases.required(req, cfg):
        tc_ok, tc_problems, _ = testcases.check_req(sys.modules[__name__], req, cfg)
        problems += [f"test cases: {p}" for p in tc_problems]
    targets = ship_targets(req, cfg)
    files = sorted(f for t in targets for f in t[3])
    tier, hits = risk_tier(files, cfg)
    if tier in cfg["autopilot"]["plan_approval_for"] and not plan_approved(req, cfg):
        problems.append(f"changes touch {tier}-risk files ({', '.join(hits['high'][:5])}) without plan approval")
    outside = [f for f in files if req.scope and not gmatch(f, req.scope) and not gmatch(f, cfg["always_allowed"])]
    if outside:
        problems.append(f"files changed outside scope: {', '.join(outside[:8])}")
    verify = []
    for name, d, rcfg, _ in targets:
        tag = f"{name}: " if name else ""
        dirty = [l[3:] for l in sh("git", "status", "--porcelain", "--untracked-files=no", strip=False, cwd=d).splitlines()
                 if l and not l[3:].startswith(".sdlc/")]
        if dirty:
            problems.append(f"{tag}uncommitted changes ({', '.join(dirty[:5])}) - commit them "
                            f"(`type(scope): {req.id} summary`) first")
        if is_protected(current_branch(d), rcfg):
            problems.append(f"{tag}on protected branch {current_branch(d)}")
    for name, d, rcfg, _ in targets:
        for key in ("test_command", "lint_command", "build_command"):
            c = rcfg[key]
            if not c or problems:
                continue
            print(f"running {name + ': ' if name else ''}{c} ...")
            ok = subprocess.run(c, shell=True, cwd=d, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT).returncode == 0
            verify.append(f"- [{'x' if ok else ' '}] {name + ': ' if name else ''}`{c}`")
            if not ok:
                problems.append(f"{name + ': ' if name else ''}`{c}` failed")
    if problems:
        print(f"SHIP BLOCKED for {req.id}:\n  - " + "\n  - ".join(problems))
        log_event(req.id, {"event": "ship_blocked", "problems": problems})
        sys.exit(1)
    title = f"{req.id}: {req.title}"[:120]
    if a.dry_run:
        for name, d, rcfg, tfiles in targets:
            base = pr_base(req, rcfg)
            body = pr_body(req, cfg, tier, "\n".join(verify) or "- (no commands configured)", tfiles)
            print(f"DRY RUN - would push {current_branch(d)}{' in ' + name if name else ''} and open PR into {base}:"
                  f"\n# {title}\n{body}")
        return
    reg = read_json(REGISTRY, {})
    for f in files:
        reg.setdefault(f, [])
        if req.id not in reg[f]:
            reg[f].append(req.id)
    write_json(REGISTRY, reg)
    set_meta(req.path, "status", "in-review")
    commit_tracker(req.id, "mark in review")
    urls = {}
    for name, d, rcfg, tfiles in targets:
        if subprocess.run(["git", "push", "-u", "origin", "HEAD"], cwd=d).returncode != 0:
            sys.exit(f"git push failed{' in ' + name if name else ''}")
        bf = os.path.join(SDLC, ".pr_body.md")
        with open(bf, "w") as f:
            f.write(pr_body(req, cfg, tier, "\n".join(verify) or "- (no commands configured)", tfiles))
        existing = sh("gh", "pr", "view", "--json", "url", "-q", ".url", cwd=d)
        base = pr_base(req, rcfg)
        if existing:
            subprocess.run(["gh", "pr", "edit", "--title", title, "--body-file", bf], cwd=d)
            urls[name] = existing
        else:
            r = subprocess.run(["gh", "pr", "create", "--base", base, "--title", title, "--body-file", bf],
                               cwd=d, capture_output=True, text=True)
            if r.returncode != 0:
                sys.exit(f"gh pr create failed{' in ' + name if name else ''}: {r.stderr.strip()}")
            urls[name] = r.stdout.strip().splitlines()[-1]
        os.remove(bf)
    if len(urls) > 1:          # cross-link the PRs of one ticket
        for name, d, rcfg, tfiles in targets:
            others = "\n".join(f"- {n}: {u}" for n, u in urls.items() if n != name)
            bf = os.path.join(SDLC, ".pr_body.md")
            with open(bf, "w") as f:
                f.write(pr_body(req, cfg, tier, "\n".join(verify) or "- (no commands configured)", tfiles,
                                f"\n## Related pull requests ({req.id})\nMerge together:\n{others}\n"))
            subprocess.run(["gh", "pr", "edit", "--body-file", bf], cwd=d)
            os.remove(bf)
    url = ", ".join(f"{n}: {u}" if n else u for n, u in urls.items())
    set_meta(req.path, "pr", url)
    log_event(req.id, {"event": "shipped", "pr": url, "risk": tier, "files": files})
    commit_tracker(req.id, "link PR")
    if not workspace_repos(cfg):
        subprocess.run(["git", "push", "-q", "origin", "HEAD"], cwd=ROOT)
    if req.meta.get("source") == "jira":
        try:
            jira_comment(req.id, f"🤖 Pull request{'s' if len(urls) > 1 else ''} ready for review: {url}\nRisk: {tier}. "
                                 f"All {len(req.acs)} acceptance criteria met.")
            jira_transition(req.id, cfg["jira"]["statuses"].get("review"))
        except JiraError as e:
            print(f"warning: {e}", file=sys.stderr)
    print(f"SHIPPED {req.id}: {url}  (status in-review; a human must review and merge)")


REVIEW_DIR = os.path.join(SDLC, "reviews")


def read_review(rid):
    return read_json(os.path.join(REVIEW_DIR, f"{rid}.json"), None)


def review_context(req):
    """What the reviewer checks the diff against: criteria, scenarios with their tests, and the written test cases."""
    import testcases
    acs = "\n".join(f"- [{'x' if x['done'] else ' '}] {x['id']}: {x['text']}" for x in req.acs) or "- none"
    scns = "\n".join(f"- {s['id']} {s['name']} -> {', '.join(s['tests']) or 'NO TEST'}"
                     for s in scenario_coverage(req.id)) or "- none"
    tcs = testcases.table(sys.modules[__name__], req) or "- none written"
    scope = "\n".join(f"- `{g}`" for g in req.scope) or "- (not set)"
    return f"""# Review context for {req.id}: {req.title}

Check the diff against this, not only for bugs. For every test case: is the behaviour in the diff, and does an
automated test assert its expected result (or is it marked manual)? For every criterion: is it really met? A gap is
an important finding.

## Acceptance criteria
{acs}

## Scenarios -> tests
{scns}

## Test cases
{tcs}

## Scope
{scope}
"""


def cmd_review(a):
    """Record (or show) the review of a shipped PR: how many findings, how many important, how many fixed."""
    req = need_req(a.req)
    if a.action == "context":
        print(review_context(req))
        return
    if a.action == "show":
        rv = read_review(req.id)
        print(json.dumps(rv, indent=2) if a.json else (
            f"{req.id}: no review recorded" if not rv else
            f"{req.id}: " + (f"waived ({rv['waived']})" if rv.get("waived") else
                             f"{rv['found']} found, {rv['important']} important, {rv['fixed']} fixed, "
                             f"{rv['rounds']} round(s)") + f" by {rv.get('agent')} at {rv['at']}"))
        return
    nums = [a.found, a.important, a.fixed]
    if not a.waive and any(n is None for n in nums):
        sys.exit("give --found, --important and --fixed (or --waive \"reason\")")
    if not a.waive and (min(nums) < 0 or a.important > a.found or a.fixed > a.found):
        sys.exit("--important and --fixed can't be more than --found, and none can be negative")
    import neutral
    rv = {"req": req.id, "at": now(), "user": git_user(), "agent": neutral.agent_name(),
          "found": a.found or 0, "important": a.important or 0, "fixed": a.fixed or 0, "rounds": a.rounds,
          "tools": a.tool or [], "pr": req.meta.get("pr", "")}
    if a.waive:
        rv["waived"] = a.waive
    os.makedirs(REVIEW_DIR, exist_ok=True)
    write_json(os.path.join(REVIEW_DIR, f"{req.id}.json"), rv)
    log_event(req.id, {"event": "review_recorded", **{x: rv[x] for x in ("found", "important", "fixed", "rounds")},
                       **({"waived": a.waive} if a.waive else {})})
    left = rv["important"] - rv["fixed"]
    print(f"review recorded for {req.id}: " + (f"waived ({a.waive})" if a.waive else
          f"{rv['found']} found, {rv['important']} important, {rv['fixed']} fixed"
          + (f", {left} important still open" if left > 0 else "")))


def cmd_workflow(a):
    import workflow as wf
    k = sys.modules[__name__]
    if not os.path.isdir(SDLC) and a.action in ("status", "resume") and a.json:
        print(json.dumps(wf.project_status(k), indent=2))
        return
    if not os.path.isdir(SDLC) and a.action == "start" and a.name in ("setup", "onboard"):
        cmd_init(a)
    if not os.path.isdir(SDLC) and a.action not in ("list",):
        sys.exit(f"This repo is not set up yet (no .sdlc/). Run `{TOOL} init` or start the setup workflow.")
    if a.action == "list":
        defs = wf.load_defs()
        if a.json:
            print(json.dumps(wf.project_status(k)["workflows"], indent=2))
            return
        for w in defs.values():
            print(f"{w['id']:12} {w.get('menu', {}).get('group', '-'):8} {len(w['steps'])} steps  {w['title']}")
    elif a.action == "start":
        if not a.name:
            sys.exit("usage: sdlc workflow start <name> [--ticket KEY]")
        try:
            wf.start(k, a.name, a.ticket, dict(x.split("=", 1) for x in a.input or []), getattr(a, "from_step", None))
        except (KeyError, RuntimeError) as e:
            sys.exit(str(e).strip("'\""))
        print(wf.card(k))
    elif a.action == "approve":
        code, text = wf.approve_from_terminal(k, a.name, a.reject, a.reason or "")
        print(text)
        sys.exit(code)
    elif a.action == "next":
        code, text = wf.advance(k)
        print(text)
        sys.exit(code)
    elif a.action in ("status", "resume", "card"):
        st = wf.load_state(k)
        if not st.get("active"):
            if a.json:
                print(json.dumps(wf.project_status(k), indent=2))
            else:
                last = st["finished"][-1] if st["finished"] else None
                print("No workflow is running." + (f" Last: {last['title']} ({last['outcome']}, {last['ended'][:16]})" if last else ""))
            return
        if a.json:
            print(json.dumps(wf.project_status(k), indent=2))
            return
        print(wf.card(k))
        if a.action != "card":
            results, gates, ok, _ = wf.evaluate(k, cheap_only=True)
            print("\nProgress on this step:")
            for r in results:
                print(f"  [{'ok' if r[0] else ('--' if r[0] is None else '  ')}] {r[1]}")
    elif a.action == "abort":
        print(wf.abort(k, a.reason or ""))


def cmd_usage(a):
    import usage
    events = usage.load(sys.modules[__name__], a.req, a.workflow, a.since)
    if not events:
        print("No token usage recorded yet" + (f" for {a.req or a.workflow}" if (a.req or a.workflow) else "") + ".")
        return
    by = {"step": ("workflow", "step"), "req": ("req",), "model": ("model",), "workflow": ("workflow",),
          "day": ("day",)}[a.by]
    if a.by == "day":
        for e in events:
            e["day"] = e["timestamp"][:10]
    rows = usage.summarize(events, by, usage.price_table(config()))
    if a.json:
        print(json.dumps([{**dict(zip(by, k)), **v} for k, v in rows.items()], indent=2))
        return
    print(f"{' / '.join(by):28} {'input':>8} {'output':>8} {'cache w':>8} {'cache r':>8} {'total':>8}  cost")
    tot = {"total_tokens": 0}
    for key, r in rows.items():
        c = f"${r['cost_usd']:.2f}" if r["priced"] else "-"
        print(f"{' / '.join(key)[:28]:28} {usage.fmt(r['input_tokens']):>8} {usage.fmt(r['output_tokens']):>8} "
              f"{usage.fmt(r['cache_creation_input_tokens']):>8} {usage.fmt(r['cache_read_input_tokens']):>8} "
              f"{usage.fmt(r['total_tokens']):>8}  {c}")
        tot["total_tokens"] += r["total_tokens"]
    print(f"{'total':28} {'':>8} {'':>8} {'':>8} {'':>8} {usage.fmt(tot['total_tokens']):>8}")


def cmd_workspace(a):
    cp = os.path.join(SDLC, "config.json")
    if not os.path.exists(cp):
        sys.exit(f"Run `{TOOL} init` first.")
    user = read_json(cp, {})
    ws = user.setdefault("workspace", {}).setdefault("repos", {})
    if a.action == "detect":
        found = detect_repos(ROOT)
        new = [p for p in found if p not in [(r.get("path") or n) for n, r in ws.items()]]
        for path in new:
            ws[os.path.basename(path)] = {"path": path}
        if new:
            write_json(cp, user)
        print(f"Repos in this workspace: {', '.join(found) or 'none found'}" + (f" (added {', '.join(new)})" if new else ""))
    elif a.action == "add":
        if not a.name or not a.path:
            sys.exit(f"usage: {TOOL} workspace add NAME PATH [--primary main] [--test-cmd ...]")
        r = ws.setdefault(a.name, {})
        r["path"] = a.path.strip("/")
        for k, v in (("primary_branch", a.primary), ("test_command", a.test_cmd), ("lint_command", a.lint_cmd),
                     ("build_command", a.build_cmd)):
            if v is not None:
                r[k] = v
        write_json(cp, user)
        print(f"{a.name}: {r}")
    elif a.action == "remove":
        ws.pop(a.name, None)
        write_json(cp, user)
        print(f"removed {a.name}")
    cfg = config()
    for r in workspace_repos(cfg):
        ok = os.path.exists(os.path.join(r["abs"], ".git"))
        print(f"  {r['name']:14} {r['path']:24} {current_branch(r['abs']) if ok else 'NOT A GIT REPO':20} "
              f"primary={r['primary_branch']} test={r['test_command'] or '-'}")
    if not workspace_repos(cfg):
        print("Not a workspace (single repo).")


PROJECT_DOCS = ("project.md", "architecture.md", "conventions.md", "testing.md", "glossary.md")
TEMPLATES = os.path.join(HERE, "templates")


def doc_todos(path):
    """{section: number of TODO lines} for a project doc."""
    out, sec = {}, "(top)"
    with open(path) as f:
        for line in f:
            if line.startswith("## "):
                sec = line[3:].strip()
            elif re.match(r"^\s*(\|\s*)?TODO\b", line):
                out[sec] = out.get(sec, 0) + 1
    return out


def doc_verified(path):
    try:
        with open(path) as f:
            m = re.search(r"Last verified:\s*(\d{4}-\d{2}-\d{2})", f.read())
        return m.group(1) if m else None
    except OSError:
        return None


def cmd_docs(a):
    today = dt.date.today().isoformat()
    if a.action == "init":
        os.makedirs(os.path.join(SDLC, "decisions"), exist_ok=True)
        made = []
        for name in PROJECT_DOCS + ("decisions/0000-template.md",):
            dst = os.path.join(SDLC, name)
            if not os.path.exists(dst) or a.force:
                with open(os.path.join(TEMPLATES, name)) as f:
                    text = f.read().replace("{date}", today)
                with open(dst, "w") as f:
                    f.write(text)
                made.append(rel(dst))
        cp = os.path.join(ROOT, "CLAUDE.md")
        ws_note = " (in each repo)" if workspace_repos(config()) else ""
        with open(os.path.join(TEMPLATES, "CLAUDE.md")) as f:
            tpl = f.read().replace("{date}", today).replace("{workflow_note}", ws_note)
        if not os.path.exists(cp):
            with open(cp, "w") as f:
                f.write(tpl.replace("{project}", os.path.basename(ROOT)).replace(
                    "{one_line}", "TODO: one line on what this project is."))
            made.append("CLAUDE.md")
        elif ".sdlc/project.md" not in open(cp).read():
            block = tpl.split("This project uses the SDLC kit.", 1)[1]
            with open(cp, "a") as f:
                f.write("\n## Project docs (SDLC kit)\n\nThis project uses the SDLC kit." + block)
            made.append("CLAUDE.md (added a Project docs section)")
        print("Created: " + (", ".join(made) or "nothing (all docs exist)"))
    elif a.action == "touch":
        for name in a.docs or []:
            p = os.path.join(ROOT, name) if os.path.exists(os.path.join(ROOT, name)) else os.path.join(SDLC, name)
            text = open(p).read()
            text, n = re.subn(r"Last verified:\s*\d{4}-\d{2}-\d{2}", f"Last verified: {today}", text)
            if not n:
                sys.exit(f"{rel(p)} has no 'Last verified:' line")
            with open(p, "w") as f:
                f.write(text)
            print(f"{rel(p)}: Last verified {today}")
    else:   # check
        bad = 0
        for name in ("CLAUDE.md",) + PROJECT_DOCS:
            p = os.path.join(ROOT, name) if name == "CLAUDE.md" else os.path.join(SDLC, name)
            if not os.path.exists(p):
                print(f"  {name:18} missing")
                bad += 1
                continue
            todos = doc_todos(p)
            bad += bool(todos)
            print(f"  {name:18} verified {doc_verified(p) or '-':10}  "
                  + ("complete" if not todos else "TODO in: " + ", ".join(todos)))
        sys.exit(1 if bad else 0)


def cmd_migrate(a):
    """Move a repo from the legacy copy-install to the plugin: drop the copied hooks and the CLAUDE.md import."""
    sp = os.path.join(ROOT, ".claude", "settings.json")
    settings = read_json(sp, None)
    removed = 0
    if settings and "hooks" in settings:
        for event in list(settings["hooks"]):
            kept = []
            for g in settings["hooks"][event]:
                hs = [h for h in g.get("hooks", []) if ".claude/sdlc/sdlc.py" not in h.get("command", "")]
                removed += len(g.get("hooks", [])) - len(hs)
                if hs:
                    kept.append({**g, "hooks": hs})
            if kept:
                settings["hooks"][event] = kept
            else:
                del settings["hooks"][event]
        if not settings["hooks"]:
            del settings["hooks"]
        if removed and not a.dry_run:
            write_json(sp, settings)
    print(f"{'would remove' if a.dry_run else 'removed'} {removed} legacy hook(s) from .claude/settings.json")
    cp = os.path.join(ROOT, "CLAUDE.md")
    if os.path.exists(cp):
        lines = open(cp).read().splitlines(keepends=True)
        keep = [l for l in lines if l.strip() not in ("@.claude/steering/sdlc.md", "## SDLC workflow")]
        if len(keep) != len(lines):
            if not a.dry_run:
                with open(cp, "w") as f:
                    f.writelines(keep)
            print(f"{'would remove' if a.dry_run else 'removed'} the steering import from CLAUDE.md")
    left = [d for d in (".claude/sdlc", ".claude/steering", ".claude/skills/req-tracker", ".claude/skills/scenario-dev",
                        ".claude/skills/env-manager", ".claude/skills/ticket-autopilot", ".claude/skills/project-setup",
                        ".claude/agents/requirement-analyst.md", ".claude/agents/requirement-verifier.md",
                        ".claude/commands/pick.md", ".claude/commands/setup-project.md")
            if os.path.exists(os.path.join(ROOT, d))]
    if left:
        print("Legacy kit files are still in the repo (not deleted; remove them in a commit when you are ready):")
        print("\n".join(f"  {d}" for d in left))
    print(".sdlc/ data is unchanged.")


def cmd_jira(a):
    cfg = config()
    try:
        if a.action == "check":
            me = jira_request("GET", "myself")
            print(f"Jira OK: {jira_cfg()['base_url']} as {me.get('displayName') or me.get('name')}")
        elif a.action == "get":
            t = jira_issue(a.arg)
            print(json.dumps(t, indent=2) if a.json else
                  f"{t['key']} [{t['type']}/{t['status']}/{t['priority']}] {t['summary']}\n{t['url']}\n\n{t['description']}\n\n"
                  f"Acceptance criteria found: {len(extract_acs(t))}")
        elif a.action == "next":
            jql = cfg["jira"]["ready_jql"].replace("{project}", jira_cfg()["project_key"] or "EMPTY")
            for i in jira_search(jql, a.limit):
                print(f"{i['key']:10} {i['priority']:8} {i['type']:8} {i['summary']}")
        elif a.action == "comment":
            jira_comment(a.arg, a.text or sys.stdin.read())
            print("comment posted")
        elif a.action == "transition":
            print("moved" if jira_transition(a.arg, a.text) else "not moved")
    except JiraError as e:
        sys.exit(str(e))


# ------------------------------------------------------------------- main

def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "hook":
        try:
            data = json.load(sys.stdin)
        except Exception:
            data = {}
        try:
            {"pre": hook_pre, "post": hook_post, "stop": hook_stop, "session": hook_session, "prompt": hook_prompt,
             "subagent-stop": hook_subagent_stop, "session-end": hook_session_end}[sys.argv[2]](data)
        except SystemExit:
            raise
        except Exception as e:  # a bug in a hook must never wedge the session
            print(f"sdlc hook {sys.argv[2]} error: {e}", file=sys.stderr)
        return

    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)     # `sdlc ... | head` should not print a traceback
    p = argparse.ArgumentParser(prog="sdlc", description="Requirement tracker, guards, change log, scenarios, env.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create .sdlc/ and gitignore entries").set_defaults(fn=cmd_init)
    s = sub.add_parser("new", help="create a draft requirement + scenario file")
    s.add_argument("title")
    s.add_argument("--scope", nargs="*")
    s.add_argument("--type", choices=sorted(REQ_TYPES), default="feature", help="decides the branch prefix")
    s.set_defaults(fn=cmd_new)
    s = sub.add_parser("start", help="mark a requirement active (optionally create/switch its branch)")
    s.add_argument("req", nargs="?")
    s.add_argument("--branch", action="store_true")
    s.set_defaults(fn=cmd_start)
    sub.add_parser("list", help="list requirements").set_defaults(fn=cmd_list)
    for name, fn, hlp in (("status", cmd_status, "show a requirement in detail"),
                          ("scenarios", cmd_scenarios, "scenario -> test coverage (exit 1 if gaps)")):
        s = sub.add_parser(name, help=hlp)
        s.add_argument("req", nargs="?")
        s.set_defaults(fn=fn)
    s = sub.add_parser("check", help="tick acceptance criteria")
    s.add_argument("req")
    s.add_argument("ac", nargs="+")
    s.set_defaults(fn=cmd_check)
    s = sub.add_parser("done", help="verify and close a requirement")
    s.add_argument("req", nargs="?")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_done)
    s = sub.add_parser("log", help="show the change log")
    s.add_argument("req", nargs="?")
    s.add_argument("-n", type=int, default=40)
    s.set_defaults(fn=cmd_log)
    s = sub.add_parser("analyze", help="analyse the current branch against requirements")
    s.add_argument("--base")
    s.set_defaults(fn=cmd_analyze)
    s = sub.add_parser("env", help="manage .env files without exposing values")
    s.add_argument("action", choices=["list", "check", "diff", "sync-example", "set", "use"])
    s.add_argument("key", nargs="?", help="KEY for set, PROFILE for use")
    s.add_argument("--file", default=".env")
    s.add_argument("--value")
    s.set_defaults(fn=cmd_env)
    s = sub.add_parser("setup", help="write project standards: branches, PR template, CI, workflow doc")
    s.add_argument("--primary", help="production branch (default: origin HEAD or main)")
    s.add_argument("--integration", help="optional integration branch, e.g. develop")
    s.add_argument("--test-cmd", dest="test_cmd")
    s.add_argument("--build-cmd", dest="build_cmd")
    s.add_argument("--lint-cmd", dest="lint_cmd")
    s.add_argument("--jira-url", dest="jira_url")
    s.add_argument("--jira-project", dest="jira_project")
    s.add_argument("--jira-server", action="store_true", help="Jira Server/Data Center (REST v2)")
    s.add_argument("--no-ci", action="store_true")
    s.add_argument("--state-tracking", dest="state_tracking", choices=["committed", "local"],
                   help="commit workflow state and token usage with the project, or keep them on this machine")
    s.add_argument("--repo", help="workspace: write this repo's standards (its .github/, docs/WORKFLOW.md, branches)")
    s.add_argument("--force", action="store_true", help="overwrite existing templates")
    s.set_defaults(fn=cmd_setup)
    s = sub.add_parser("pick", help="autopilot: fetch a Jira ticket, create requirement + branch")
    s.add_argument("ticket")
    s.add_argument("--offline", help="read the ticket from a JSON file instead of Jira (testing)")
    s.add_argument("--no-git", action="store_true")
    s.set_defaults(fn=cmd_pick)
    s = sub.add_parser("risk", help="classify the requirement's risk tier and check the plan-approval gate")
    s.add_argument("req", nargs="?")
    s.set_defaults(fn=cmd_risk)
    s = sub.add_parser("escalate", help="hand the ticket to a human (Jira comment, status blocked)")
    s.add_argument("req")
    s.add_argument("message", nargs="?")
    s.add_argument("--plan", action="store_true", help="include the plan for approval")
    s.add_argument("--offline", action="store_true")
    s.set_defaults(fn=cmd_escalate)
    s = sub.add_parser("ship", help="verify, push the branch, open/update the PR, update Jira")
    s.add_argument("req", nargs="?")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_ship)
    s = sub.add_parser("review", help="the review of a shipped PR: context (what to check against) | record | show")
    s.add_argument("action", choices=["context", "record", "show"])
    s.add_argument("req", nargs="?")
    s.add_argument("--found", type=int, help="findings the review reported")
    s.add_argument("--important", type=int, help="of those, how many were important (bugs, security)")
    s.add_argument("--fixed", type=int, help="how many findings were fixed and pushed")
    s.add_argument("--rounds", type=int, default=1, help="review rounds run (at most 2 fix rounds)")
    s.add_argument("--tool", action="append", help="what reviewed it, e.g. code-review, security-review, ci")
    s.add_argument("--waive", metavar="REASON", help="no review could run; say why (the human reviewer sees it)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_review)
    s = sub.add_parser("workflow", help="guided workflows: list | start NAME | next | status | resume | card | approve [GATE] | abort")
    s.add_argument("action", choices=["list", "start", "next", "status", "resume", "card", "approve", "abort"])
    s.add_argument("name", nargs="?")
    s.add_argument("--ticket", help="Jira key or requirement id this run works on")
    s.add_argument("--input", action="append", help="key=value passed to the workflow")
    s.add_argument("--reason", help="abort: why; approve: a note kept with the answer")
    s.add_argument("--reject", action="store_true", help="approve: record a rejection instead")
    s.add_argument("--from", dest="from_step", help="start at this step id, or 'auto' to pick up a started requirement where its files say it is (earlier steps are recorded as skipped)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_workflow)
    s = sub.add_parser("usage", help="token usage per workflow step, requirement, model or day")
    s.add_argument("req", nargs="?")
    s.add_argument("--workflow")
    s.add_argument("--since", type=int, metavar="DAYS")
    s.add_argument("--by", choices=["step", "req", "model", "workflow", "day"], default="step")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_usage)
    s = sub.add_parser("dashboard", help="a web page with requirements, the running workflow, approvals and tokens")
    s.add_argument("--serve", action="store_true", help="serve it on 127.0.0.1, rebuilt on every load")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--out", help="write the page here instead of .sdlc/dashboard.html")
    s.add_argument("--open", action="store_true", help="open it in the browser")
    s.set_defaults(fn=lambda a: __import__("dashboard").cmd(sys.modules[__name__], a))
    s = sub.add_parser("workspace", help="several git repos as one project: list | detect | add NAME PATH | remove NAME")
    s.add_argument("action", choices=["list", "detect", "add", "remove"])
    s.add_argument("name", nargs="?")
    s.add_argument("path", nargs="?")
    s.add_argument("--primary")
    s.add_argument("--test-cmd", dest="test_cmd")
    s.add_argument("--lint-cmd", dest="lint_cmd")
    s.add_argument("--build-cmd", dest="build_cmd")
    s.set_defaults(fn=cmd_workspace)
    s = sub.add_parser("release", help="collect changes since the last tag into draft notes, or prepare VERSION")
    s.add_argument("action", choices=["collect", "prepare"])
    s.add_argument("version", nargs="?")
    s.add_argument("--since", help="tag or commit to start from (default: the latest tag on the base branch)")
    s.set_defaults(fn=cmd_release)
    s = sub.add_parser("docs", help="project docs for Claude: init | check | touch DOC...")
    s.add_argument("action", choices=["init", "check", "touch"])
    s.add_argument("docs", nargs="*")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_docs)
    s = sub.add_parser("migrate", help="switch a repo from the legacy install.sh copy to the plugin")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_migrate)
    s = sub.add_parser("jira", help="Jira helpers: check | get KEY | next | comment KEY TEXT | transition KEY STATUS")
    s.add_argument("action", choices=["check", "get", "next", "comment", "transition"])
    s.add_argument("arg", nargs="?")
    s.add_argument("text", nargs="?")
    s.add_argument("--json", action="store_true")
    s.add_argument("--limit", type=int, default=10)
    s.set_defaults(fn=cmd_jira)
    import neutral
    neutral.add_parsers(sub, sys.modules[__name__])
    import testcases
    testcases.add_parser(sub, sys.modules[__name__])
    try:                       # the copy CI runs (.github/sdlc/) ships without these
        import portable
        portable.add_parser(sub, lambda: ROOT)
    except ImportError:
        pass
    try:
        import pack
        pack.add_parser(sub, lambda a: pack.cmd_prepare(sys.modules[__name__], a))
    except ImportError:
        pass
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
