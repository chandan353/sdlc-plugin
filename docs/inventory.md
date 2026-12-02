# SDLC Kit v1: inventory

Source: `~/projects/appzlogic/airsteel/sdlc-kit/` (copied, never modified), imported unchanged as the
first commit of this repo. 16 files, Python 3 stdlib only. Last edited 2026-10-14.
`__pycache__/` was left out.

## What each piece does, and where it goes in the plugin

| v1 file | What it does | Plugin destination | What must change |
|---|---|---|---|
| `.claude/sdlc/sdlc.py` (1,746 lines, 17 subcommands) | Tracker CLI (`init new start list status check scenarios done log analyze env setup pick risk escalate ship jira`) plus the four hook handlers (`hook pre/post/stop/session`) | **Core**: `core/sdlc.py`, IDE-neutral. Hook handlers move to a thin adapter, `adapters/claude/hooks.py`, that imports the core | `TOOL = "python3 .claude/sdlc/sdlc.py"` is printed in ~15 user-facing messages and in every skill. In a plugin the script is at `${CLAUDE_PLUGIN_ROOT}/...`, not in the repo, so messages must use a stable short name (see design: an `sdlc` shim). `find_root()` already uses `CLAUDE_PROJECT_DIR` or git, so the data folder `.sdlc/` stays in the repo unchanged |
| `.claude/settings.json` | Registers 4 hooks with `$CLAUDE_PROJECT_DIR/.claude/sdlc/sdlc.py` | `hooks/hooks.json` using `${CLAUDE_PLUGIN_ROOT}` | Path changes. New hooks added: `UserPromptSubmit` (workflow reminder), SessionStart output becomes the router context |
| `.claude/steering/sdlc.md` + `CLAUDE.md.snippet` | Always-on rules, pulled in by `@.claude/steering/sdlc.md` in the repo's CLAUDE.md | Steering text is injected by the SessionStart hook instead of an `@import` (a plugin can't add to a repo's CLAUDE.md without writing to it). Generated `CLAUDE.md` from the setup workflow points to `.sdlc/*.md` docs | Remove the `@.claude/...` import; rules section 7/8 reference `/pick` which becomes a namespaced command |
| `skills/req-tracker` | Create/start/resume/finish requirements | Skill `requirement-tracking` (renamed), used by every build-type workflow | Command paths |
| `skills/scenario-dev` | Gherkin scenarios, test-first loop | Splits into `scenarios` (writing) and `test-first-implementation` (the build loop) | Command paths |
| `skills/env-manager` | `.env` handling without exposing secrets | Skill `env-manager` (kept) | Command paths. The "ask the user to run this in their terminal" instruction needs the absolute plugin path or the `sdlc` shim |
| `skills/project-setup` | Branching/PR/CI/Jira standards → `sdlc setup` | Becomes steps 4–6 of the **setup** workflow; skill renamed `project-standards` | Path. Generated CI is Node-only (`npm ci`, test, lint, build); needs a stack switch |
| `skills/ticket-autopilot` | Jira ticket → PR in 5 phases | Becomes the **feature** workflow fed by Jira (`source: jira`). Its phases map 1:1 to workflow steps | Gates move from prose into workflow data; skill shrinks to the Jira-specific parts (`pick`, `escalate`, `ship`) as `pr-and-jira-handoff` |
| `agents/requirement-analyst` | Fills ACs/scope/scenarios from a ticket; writes only `.sdlc/` | Plugin agent, unchanged | none |
| `agents/requirement-verifier` | Independent read-only check of the diff vs ACs | Plugin agent, used by the verification step of every build workflow | Command paths |
| `commands/pick.md` | `/pick KEY` → ticket-autopilot | Alias: starts the feature workflow with `source=jira` | Plugin commands are namespaced (`/sdlc:pick`); see design for the alias question |
| `commands/setup-project.md` | `/setup-project` → project-setup | Alias: starts the setup workflow at the standards step | Same namespacing |
| `.claude/sdlc/autopilot.sh` | Headless `claude -p "/pick KEY"` with a tool allowlist | Kept in `bin/`, updated to the namespaced command and plugin path | Allowlist entries `Bash(python3 .claude/sdlc/sdlc.py:*)` must change to the shim |
| `install.sh` | Copies `.claude/` into a repo, merges hooks, appends the CLAUDE.md import, runs `init` | Kept as a **fallback** for machines without plugin support, renamed `install-legacy.sh`; plus a `migrate` step that removes v1 hooks from a repo moving to the plugin | Must not run alongside the plugin, or every guard fires twice |
| `README.md` | Overview | Replaced by `docs/user-guide.md` + a short README | Rewrite |

## Data the kit keeps in each repo (unchanged)
`.sdlc/requirements/*.md`, `.sdlc/scenarios/*.feature`, `.sdlc/changelog/*.jsonl`, `.sdlc/registry.json`,
`.sdlc/config.json`, `.sdlc/env.schema.json`, `.sdlc/active` (gitignored), `.sdlc/runs/` (gitignored).
New in the plugin: `.sdlc/state.json` (workflow state) and the setup docs (`project.md`, `architecture.md`, ...).

## Assumptions that break when the kit becomes a plugin
1. **Script lives in the repo.** Every skill, message and the autopilot allowlist call
   `python3 .claude/sdlc/sdlc.py`. In a plugin it lives in the plugin cache.
2. **Steering via CLAUDE.md import.** A plugin can't silently add an `@import` to every repo.
3. **Hooks in project settings.** v1 hooks live in each repo's `.claude/settings.json`; with the plugin they come
   from `hooks/hooks.json`. A repo that has both runs every guard twice.
4. **Node stack.** `setup` writes a Node CI file and the default risk globs are Air & Steel paths
   (`razorpay`, `prisma/**`, `src/routes/**`). These become stack-specific defaults chosen in the setup interview.
5. **`.sdlc/config` in the brief is `.sdlc/config.json`** in the code. The plugin keeps `config.json`.

## Not found in the kit
- **The mock Jira** the brief refers to isn't in `sdlc-kit/`. It was presumably a separate script used during the
  v1 trial. Phase 7 needs it; if it can't be found, I'll write a small stdlib mock (`tests/mock_jira.py`).
- **Tests**: none.
