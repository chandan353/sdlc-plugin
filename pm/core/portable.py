"""Agent Skills for other AI tools: the plugin's skills as plain SKILL.md folders for Codex, Antigravity, Cursor
and Gemini CLI.

All three read the open Agent Skills format (a folder with SKILL.md: `name` + `description` frontmatter, then
Markdown). The Claude plugin's skills use Claude-only parts (AskUserQuestion, hooks, subagent files, slash commands),
so this module turns them into tool-neutral skills when they are installed:

- `<tool> skills install [--tool codex,antigravity,cursor] [--scope user|project]`
- `<tool> skills status`, `<tool> skills uninstall`, `<tool> skills export DIR`

The same file serves both plugins (it is copied into pm/core/ by tools/sync_pm_core.py). Which plugin it belongs to
is decided by the folder it runs from, so SDLC and PM skills are always built and installed separately.
Standard library only.
"""
import json
import os
import re
import shutil
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN_ROOT = os.path.dirname(HERE)
TOOLS = ("codex", "antigravity", "cursor", "gemini")
MARKER = ".agent-skills.json"
DOCS = "docs/other-tools.md"


def kit():
    """'pm' when running from the project manager plugin's folder, else 'sdlc'."""
    return "pm" if os.path.exists(os.path.join(HERE, "pm_cli.py")) else "sdlc"


def plugin_version():
    try:
        with open(os.path.join(PLUGIN_ROOT, ".claude-plugin", "plugin.json")) as f:
            return json.load(f).get("version", "?")
    except (OSError, ValueError):
        return "?"


def home():
    return os.path.expanduser("~")


def targets(tool, scope, project_root):
    """Skill folders a tool reads. Project scope: `.agents/skills/` at the repo root, which Codex, Antigravity, Cursor
    and Gemini CLI all read. User scope: Codex, Cursor and Gemini CLI read ~/.agents/skills; Antigravity (app and its
    CLI, `agy`) reads ~/.gemini/config/skills."""
    if scope == "project":
        return [os.path.join(project_root, ".agents", "skills")]
    if tool == "antigravity":
        return [os.path.join(home(), ".gemini", "config", "skills")]
    return [os.path.join(home(), ".agents", "skills")]


# ------------------------------------------------------------------ parsing

def split_frontmatter(text):
    m = re.match(r"^---\n(.*?)\n---\n?", text, re.S)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        mm = re.match(r"^([A-Za-z_-]+):\s*(.*)$", line)
        if mm:
            v = mm.group(2).strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            meta[mm.group(1)] = v
    return meta, text[m.end():]


def yaml_str(s):
    return json.dumps(s, ensure_ascii=False)     # a JSON string is a valid YAML double-quoted scalar


# --------------------------------------------------------------- the sources

def sources():
    """(kind, short name, path) of everything that becomes a skill: skills, agents and commands."""
    out = []
    sk = os.path.join(PLUGIN_ROOT, "skills")
    for name in sorted(os.listdir(sk)) if os.path.isdir(sk) else []:
        p = os.path.join(sk, name, "SKILL.md")
        if os.path.exists(p):
            out.append(("skill", name, p))
    if kit() == "sdlc":                     # the PM plugin's agent is a persona around pm-manager: no skill of its own
        for sub, kind in (("agents", "agent"), ("commands", "command")):
            d = os.path.join(PLUGIN_ROOT, sub)
            for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
                if f.endswith(".md"):
                    out.append((kind, f[:-3], os.path.join(d, f)))
    return out


def skill_name(short):
    """The installed name. Prefixed so `verification` or `team` can't clash with other skills in a shared folder."""
    p = kit()
    return short if short == p else f"{p}-{short}"


# ------------------------------------------------------------- transforming

ASK = [   # Claude's question tool -> plain words any tool can follow
    (r"AskUserQuestion takes at most 4 options per question", "at most 4 options per question"),
    (r"\b([Aa])sk with AskUserQuestion\b", r"\1sk the user"),
    (r"\bconfirm with AskUserQuestion\b", "confirm with the user"),
    (r"\bUse AskUserQuestion when\b", "Offer numbered options when"),
    (r"\(AskUserQuestion\)", "(ask and wait for the answer)"),
    (r"\bAskUserQuestion\b", "a question to the user"),
]


FIXES = [   # sentences that describe Claude Code hooks or sessions -> what holds in any tool
    (r"Use when the user types /sdlc,", "Use when the user invokes the sdlc skill,"),
    (r"Use when the user types /pm:manager or", "Use when the user invokes the pm-manager skill or"),
    (r"`/sdlc:pick ([^`]*)`", r"the `sdlc-pick` skill (with \1)"),
    (r"; hooks enforce what each step allows\.", "; its \"Allowed\" line says what the step allows, and you keep to it."),
    (r"a blocked tool call means the step doesn't allow it, so don't work around it\.",
     "if the card doesn't allow something, don't do it or work around it."),
    (r"then ask the user\. The question must contain the gate token\s+exactly as the card prints it \(e\.g\. `\[gate:plan\]`\), "
     r"with the options \"Approve\", \"Change something\", \"Reject\"\.",
     "then ask the user to answer it in their own terminal with `sdlc workflow approve <gate>` (or `--reject`)."),
    (r"the next session gets the card again automatically; just continue\.",
     "the next session runs `sdlc workflow card` and continues."),
    (r"\(Claude analyses the code first\)", "(you analyse the code first)"),
    (r"If a hook denies an edit as out of scope, do not work around it\.",
     "If an edit would fall outside the scope, do not work around it (the git hooks reject such commits)."),
    (r"A hook blocks files outside it", "The git hooks reject commits outside it"),
    (r"\(the hooks block edits to them\)", "(do not edit them)"),
    (r"are blocked by hooks", "are off-limits"),
    (r"Hooks block these\.", "They are for people only."),
]


def rewrite(body, names, cmd_hint):
    """Make a Claude skill body tool-neutral. `names` maps short skill/agent names to installed names."""
    p = kit()
    body = body.replace("Arguments: `$ARGUMENTS`", "Arguments: whatever the user typed with the skill, if anything.")
    body = body.replace("(`$ARGUMENTS`, if any)", "(what the user asked for, if anything)")
    body = body.replace("$ARGUMENTS", "the argument the user gave")
    for pat, rep in ASK:
        body = re.sub(pat, rep, body)
    for pat, rep in FIXES:
        body = re.sub(pat, rep, body)
    # slash commands -> skills
    body = re.sub(r"(?<![\w.`/])`?/sdlc:pick`?", lambda m: f"the `{names.get('pick', 'sdlc-pick')}` skill", body)
    body = re.sub(r"(?<![\w.`/])`?/sdlc:dashboard`?", "the `sdlc-dashboard` skill", body)
    body = re.sub(r"(?<![\w.`/])`?/pm:manager`?", "the `pm-manager` skill", body)
    body = re.sub(r"(?<![\w.`/])`/sdlc`", "the `sdlc` skill", body)
    body = re.sub(r"(?<![\w.`/])/sdlc\b(?![:/.\w-])", "the `sdlc` skill", body)
    body = re.sub(r"(?<![\w.`/])`/setup-project`", "the `sdlc-setup-project` skill", body)
    # references to sibling skills and agents
    for short, full in sorted(names.items(), key=lambda kv: -len(kv[0])):
        if short == full:
            continue
        s = re.escape(short)
        body = re.sub(rf"`{s}`(?= (skill|agent))", f"`{full}`", body)
        body = re.sub(rf"\*\*{s}\*\*", f"**{full}**", body)
        body = re.sub(rf"(?<![\w`/.-]){s}(?= (skill|agent)s?\b)", full, body)
        body = re.sub(rf"(?<=Load skill\(s\): ){s}\b", full, body)
    body = re.sub(r"(\b(?:sdlc|pm)-[\w-]+`?) agent\b", r"\1 skill", body)
    body = re.sub(r"\bthe Claude Code hooks\b", "the git hooks and PR check", body)
    if cmd_hint:
        body = body.replace("<sdlc-plugin>", cmd_hint)
    return body


def tool_note(short, cmd_hint):
    """Added to the entry skills: what differs from Claude Code."""
    p = kit()
    run = f"`python3 {cmd_hint}/core/{'sdlc' if p == 'sdlc' else 'pm_cli'}.py`" if cmd_hint else \
        f"`python3 <path to the sdlc-plugin checkout>/{'' if p == 'sdlc' else 'pm/'}core/{'sdlc' if p == 'sdlc' else 'pm_cli'}.py`"
    if p == "pm":
        return f"""
## Outside Claude Code (Codex, Antigravity, Cursor)

- `pm` is a command line tool. If `pm` is not on the PATH, run {run} instead.
- When the steps above say to ask the user or to confirm, ask in plain text with short numbered options and wait
  for the answer. Never take the confirmation as given.
- The other project manager skills are installed with a `pm-` prefix: `pm-team`, `pm-guidance`, `pm-planning`,
  `pm-reporting`, `pm-daily`. Load the one that fits before acting.
- Coding work belongs to the SDLC skills (the `sdlc` and `sdlc-pick` skills), not to you.
"""
    return f"""
## Outside Claude Code (Codex, Antigravity, Cursor)

These rules replace the Claude Code hooks, so follow them yourself:

- `sdlc` is a command line tool. If `sdlc` is not on the PATH, run {run} instead.
- **The step card is your plan.** While a workflow is running, run `sdlc workflow card` at the start of every reply
  and follow it. Do only what its "Allowed" line allows; the git hooks (`sdlc hooks install`) and the PR check
  (`sdlc ci install`) reject work outside the requirement's scope, on protected branches, or with secrets.
- **Skill names on the card** are short: a card's `verification` is the `sdlc-verification` skill here, and
  `requirement-verifier` is the `sdlc-requirement-verifier` skill. Load the `sdlc-` skill the card names.
- **Agents on the card**: run that skill as a separate subagent if your tool has them; otherwise do it yourself as a
  separate pass that reads the files fresh instead of trusting your earlier work.
- **Questions**: ask in plain text with short numbered options, a few at a time, and wait for the answers.
- **Approval gates**: show the facts the card lists, from real files and command output. Then ask the user to run
  `sdlc workflow approve <gate>` (or `--reject`) in their own terminal. Never run that command yourself, never say a
  gate is approved before `sdlc workflow next` accepts it, and never edit `.sdlc/state.json`.
- **Secrets**: never open, print or edit `.env` files; use `sdlc env list|check|set`.
- **Commits** end with a trailer naming your tool, e.g. `Agent: codex`, `Agent: antigravity` or `Agent: cursor`.
- Token use per step (`sdlc usage`) is only recorded in Claude Code.
"""


def build(dest, cmd_hint=None):
    """Write every skill of this kit into dest/<name>/SKILL.md. Returns the names written."""
    srcs = sources()
    names = {short: skill_name(short) for _, short, _ in srcs}
    if kit() == "sdlc":
        names.update({"pick": "sdlc-pick", "dashboard": "sdlc-dashboard", "setup-project": "sdlc-setup-project"})
    written = []
    for kind, short, path in srcs:
        with open(path) as f:
            meta, body = split_frontmatter(f.read())
        name = names[short]
        desc = meta.get("description", "").strip()
        if kind == "skill" and short != kit() and kit() == "sdlc":
            desc = f"SDLC skill (a step card's `{short}`). {desc}"
        elif kind == "agent":
            desc = f"SDLC check run as its own pass (a step card's agent `{short}`). {desc}"
        elif kind == "command":
            desc = f"{desc}. Part of the SDLC skills."
        body = rewrite(body, names, cmd_hint)
        desc = rewrite(desc, names, cmd_hint)
        if kind == "agent":
            body = ("Run this as a separate subagent if your tool supports subagents, with these instructions. "
                    "Otherwise do it yourself as a separate pass: re-read the files instead of relying on what you "
                    "did earlier in this conversation.\n\n" + body.lstrip())
        if kind == "command" and not body.lstrip().startswith("#"):
            body = f"# {short.replace('-', ' ').capitalize()}\n\n" + body.lstrip()
        if short in ("sdlc", "manager"):
            body = body.rstrip() + "\n" + tool_note(short, cmd_hint)
        text = (f"---\nname: {name}\ndescription: {yaml_str(desc[:1000])}\n---\n\n"
                f"<!-- Generated from the {kit()} plugin {plugin_version()} by `{kit()} skills`. Edit the plugin's "
                f"source, not this copy. -->\n\n{body.lstrip()}")
        d = os.path.join(dest, name)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "SKILL.md"), "w") as f:
            f.write(text)
        with open(os.path.join(d, MARKER), "w") as f:
            json.dump({"kit": kit(), "version": plugin_version(), "source": PLUGIN_ROOT}, f)
            f.write("\n")
        written.append(name)
    return written


# ------------------------------------------------------------------ install

def ours(d):
    try:
        with open(os.path.join(d, MARKER)) as f:
            return json.load(f).get("kit") == kit()
    except (OSError, ValueError):
        return False


def managed(folder):
    if not os.path.isdir(folder):
        return []
    return sorted(n for n in os.listdir(folder) if ours(os.path.join(folder, n)))


def remove_managed(folder):
    gone = managed(folder)
    for n in gone:
        shutil.rmtree(os.path.join(folder, n))
    return gone


def write_wrapper(bin_dir):
    """A small `sdlc` or `pm` launcher that runs this checkout, so any tool's shell can call it."""
    name = kit()
    path = os.path.join(bin_dir, name)
    script = os.path.join(HERE, "sdlc.py" if name == "sdlc" else "pm_cli.py")
    body = f"#!/bin/sh\n# {name}-agent-skills launcher\nexec python3 \"{script}\" \"$@\"\n"
    if os.path.exists(path):
        with open(path, errors="replace") as f:
            current = f.read()
        if "-agent-skills launcher" not in current and not os.path.islink(path):
            return f"left alone: {path} (not ours)"
        if current == body:
            return f"unchanged: {path}"
    elif os.path.islink(path):
        return f"left alone: {path} (a link)"
    os.makedirs(bin_dir, exist_ok=True)
    if os.path.islink(path):
        return f"left alone: {path} (a link)"
    with open(path, "w") as f:
        f.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    on_path = bin_dir in os.environ.get("PATH", "").split(os.pathsep)
    return f"wrote: {path}" + ("" if on_path else f" (add {bin_dir} to your PATH)")


def parse_tools(values):
    picked = []
    for v in values or ["all"]:
        for t in v.split(","):
            t = t.strip().lower()
            if t == "all":
                picked += list(TOOLS)
            elif t in TOOLS:
                picked.append(t)
            elif t:
                sys.exit(f"unknown tool '{t}': use {', '.join(TOOLS)} or all")
    return list(dict.fromkeys(picked))


def folders(tools, scope, project_root):
    out = {}
    for t in tools:
        for f in targets(t, scope, project_root):
            out.setdefault(f, []).append(t)
    return out


def cmd_skills(a, project_root):
    tools = parse_tools(a.tool)
    scope = a.scope
    if scope == "project" and not project_root:
        sys.exit("Project scope needs a git repo: run this in the project, or use --scope user.")
    if a.action == "export":
        if not a.dir:
            sys.exit(f"usage: {kit()} skills export DIR")
        names = build(os.path.abspath(a.dir), PLUGIN_ROOT if a.absolute else None)
        print(f"Wrote {len(names)} skills to {a.dir}: {', '.join(names)}")
        return
    where = folders(tools, scope, project_root)
    if a.action == "status":
        for f, ts in where.items():
            got = managed(f)
            print(f"{f}  ({', '.join(ts)}): " + (f"{len(got)} {kit()} skills" if got else "not installed"))
            if got and a.verbose:
                print("  " + ", ".join(got))
        return
    if a.action == "uninstall":
        for f in where:
            gone = remove_managed(f)
            print(f"removed {len(gone)} {kit()} skills from {f}")
        return
    # install: user scope may name this checkout's path; project scope is committed, so it names none
    hint = PLUGIN_ROOT if scope == "user" else None
    for f, ts in where.items():
        remove_managed(f)
        names = build(f, hint)
        print(f"{f}  ({', '.join(ts)}): {len(names)} {kit()} skills")
    if scope == "user" and not a.no_bin:
        print(write_wrapper(os.path.expanduser(a.bin_dir)))
    print()
    entry = "sdlc" if kit() == "sdlc" else "pm-manager"
    print(f"Done. Start a new session in the tool and use the `{entry}` skill "
          f"(Codex: `${entry}` or /skills; Antigravity, Cursor and Gemini CLI: /{entry}, or just ask).")
    if kit() == "sdlc":
        print("In each project, also run `sdlc rules` (AGENTS.md), `sdlc hooks install` (git hooks) and "
              "`sdlc ci install` (PR check): they enforce what the Claude hooks enforce in Claude Code.")
    if scope == "project":
        print("Commit .agents/skills/ so the whole team gets them. Each person still needs the `"
              + kit() + "` command (see " + DOCS + ").")


def add_parser(sub, project_root_fn):
    p = kit()
    s = sub.add_parser("skills", help="install these skills for Codex, Antigravity and Cursor: "
                                      "install | status | uninstall | export DIR")
    s.add_argument("action", choices=["install", "status", "uninstall", "export"])
    s.add_argument("dir", nargs="?", help="export: the folder to write the skills to")
    s.add_argument("--tool", action="append", help="codex, antigravity, cursor, gemini or all (default all; repeat or comma-separate)")
    s.add_argument("--scope", choices=["user", "project"], default="user",
                   help="user: your home folder (every project); project: .agents/skills/ in this repo, to commit")
    s.add_argument("--bin-dir", default="~/.local/bin", help=f"user scope: where to put the `{p}` launcher")
    s.add_argument("--no-bin", action="store_true", help=f"don't write the `{p}` launcher")
    s.add_argument("--absolute", action="store_true", help="export: name this checkout's path in the skills")
    s.add_argument("-v", "--verbose", action="store_true")
    s.set_defaults(fn=lambda a: cmd_skills(a, project_root_fn()))
