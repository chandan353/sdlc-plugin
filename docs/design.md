# SDLC plugin: design (phase 1, for review)

Status: proposal, 2026-10-17. Nothing below is implemented yet beyond the v1 import.
Plugin facts were checked against code.claude.com docs on 2026-10-17 (manifest, components, marketplace,
install, hooks, skills, tools reference). Items marked **(verify)** were not fully documented and get a
spike at the start of phase 2.

## 1. What the docs changed in the brief

| Brief says | Reality | What we do |
|---|---|---|
| Hook opens a menu before my first message | Not possible. SessionStart can only add context (≤10,000 chars), set a session title, and in `-p` mode a first user turn | SessionStart injects state + "show the menu on the first message". A `UserPromptSubmit` hook adds the same reminder to each prompt while no workflow is active, so any first message (even "hi") gets the menu. SessionStart also sets the **session title** to the current state, e.g. `SDLC · Feature 3/6`, which is visible before you type |
| `/pick`, `/setup-project`, `/sdlc` keep working | Plugin commands are namespaced: `/sdlc:pick`. Docs say the bare `/pick` also works when nothing else uses that name | Plugin is named `sdlc`, so the menu skill is `/sdlc` and aliases are `/sdlc:pick` and `/sdlc:setup-project`; bare `/pick` also works (checked in phase 2 with Claude Code 2.1.302) |
| Plugin replaces `install.sh` | A plugin can't ship permissions, env or status line: plugin `settings.json` only honours `agent` and `subagentStatusLine` | Guards stay in hooks (they don't need permissions). The autopilot allowlist stays in `bin/sdlc-autopilot`. Legacy `install.sh` kept as fallback |
| Steering imported from CLAUDE.md | A plugin's own CLAUDE.md isn't loaded | Steering is injected by SessionStart (short) and lives in the `workflow-router` skill (full) |
| `python3 .claude/sdlc/sdlc.py` everywhere | Plugin files live in a versioned cache (`${CLAUDE_PLUGIN_ROOT}`, changes on update). A plugin `bin/` folder is added to the Bash PATH | Ship `bin/sdlc` (a 3-line wrapper). Skills, messages and allowlists use plain `sdlc ...` |
| Workflows in YAML | YAML isn't in Python's stdlib | JSON files |
| Menu with ~10 options | AskUserQuestion limits aren't documented; from experience it takes up to 4 options per question plus "Other" **(verify)** | Two-level menu (decided) |

## 2. Repo layout

```
sdlc-plugin/
├── .claude-plugin/
│   ├── plugin.json              # name "sdlc", version, description
│   └── marketplace.json         # marketplace "appzlogic", one entry with source "./"
├── core/                        # IDE-neutral: no Claude-specific code
│   ├── sdlc.py                  # v1 CLI + new `workflow` and `status --json` commands
│   ├── workflow.py              # engine: load definitions, state, exit checks, gates
│   ├── workflows/*.json         # setup-new, onboard, feature, bugfix, hotfix, refactor, spike, docs, release
│   └── templates/               # CLAUDE.md, project/architecture/conventions/testing/glossary, ADR, requirement
├── hooks/hooks.json             # Claude adapter: calls core through adapters/claude/hook.py
├── adapters/claude/hook.py      # translates hook JSON <-> core decisions
├── skills/<name>/SKILL.md       # 16 skills (section 6)
├── agents/                      # requirement-analyst, requirement-verifier
├── commands/                    # pick.md, setup-project.md (aliases)
├── bin/sdlc, bin/sdlc-autopilot # on PATH while the plugin is enabled
├── tests/                       # unittest + fake hook JSON + mock Jira
├── legacy/install.sh            # v1 copy-install, for machines without plugin support
└── docs/                        # inventory, design, user-guide, test-run
```

The core never imports anything Claude-specific; it returns plain decisions (`allow` / `deny` + reason,
`block-stop` + reason, context text). Another IDE adds its own `adapters/<ide>/`.

Data stays in each repo's `.sdlc/` exactly as in v1, plus `.sdlc/state.json`.

## 3. Install

- Try once: `claude --plugin-dir ~/projects/appzlogic/sdlc-plugin`
- Normal: `/plugin marketplace add ~/projects/appzlogic/sdlc-plugin` then `/plugin install sdlc@appzlogic`
- Team: commit `enabledPlugins: {"sdlc@appzlogic": true}` (plus the marketplace in `extraKnownMarketplaces`
  **(verify exact schema)**) to a repo's `.claude/settings.json`; later the marketplace moves to a GitHub repo.
- Repos that used v1 `install.sh`: `sdlc migrate` removes the copied hooks and the CLAUDE.md import, otherwise every
  guard runs twice. SessionStart warns when it sees them.

## 4a. How Claude is kept on the workflow (decided 2026-10-17: everything starts from `/sdlc`)

Chandan's choice: the user types `/sdlc`, picks from the menu, and a workflow runs on its defined skills and steps.
Claude is not trusted to remember the plan. Six layers keep it on track, from soft to hard:

1. **The workflow file is the only plan.** Steps, skill per step, questions, outputs, exit checks and allowed actions
   live in `core/workflows/<name>.json`. Claude never invents steps; it asks the engine.
2. **The engine hands out one step at a time.** `sdlc workflow start` and `sdlc workflow next` print a *step card*:
   ```
   FEATURE · step 3 of 6 · Write failing tests
   Load skill: test-first-implementation
   Do: one failing test per scenario in .sdlc/scenarios/AS-142.feature
   Allowed: read, edit tests/**, edit .sdlc/**, run tests      Not allowed: source edits, commits
   Done when: every scenario has a test (sdlc scenarios AS-142) and the tests fail
   Then run: sdlc workflow next
   ```
   The `/sdlc` skill's whole job is: show the menu, run `workflow start`, then follow step cards.
3. **The step card is re-injected every turn.** A `UserPromptSubmit` hook adds the current card (short form) to each
   message, and SessionStart re-adds it after `resume` and `compact`, so a long session or a context compaction can't
   make Claude forget where it is. Every reply starts with the position line ("Feature, step 3 of 6: write failing tests").
4. **Skills are scoped to steps.** Each step names its skill(s), and the card tells Claude to load them. Workflow-only
   skills set `disable-model-invocation: true`, so Claude can't wander into, say, release-notes in the middle of a bugfix;
   the step card is how they get loaded. General skills (env-manager, codebase-analysis) stay auto-invocable.
5. **Hooks enforce the step.** PreToolUse denies anything outside the step's `allowed` list, with a reason that quotes
   the step card ("Feature step 2 is planning: source edits start at step 4"). The Stop hook refuses to end the turn
   while the step's required outputs are missing. `workflow next` refuses to advance until exit checks pass.
6. **Gates need the human.** `human-approve` gates are answered only through the question menu; a hook records the
   answer and Claude can't write approvals itself.

Heavy steps (verification, codebase analysis) can run in a forked subagent (`context: fork` in the skill) so the main
session keeps a clean context and only gets the verdict back.

Session start therefore stays light: SessionStart only adds "SDLC: <state>. Type /sdlc to start or resume" plus the
current step card if a workflow is active. No auto-menu on the first message.

## 4. Session start and router (menu content)

SessionStart (matchers `startup|resume|clear|compact`) runs `sdlc status --json` (target <300 ms, no network) and
emits `additionalContext` like:

```
SDLC state: repo set up (.sdlc/ v2). Active workflow: feature "Email login" (AS-142), step 3/6 "Write failing tests".
Open escalations: AS-139 (blocked, waiting for plan approval). In review: AS-130.
Instruction: on the user's first message, if it doesn't clearly name a task, show the SDLC menu (workflow-router skill).
If it does, say which workflow you're mapping it to and confirm before starting.
```

Detected states and what the menu offers first:

| State | First-level menu (recommended first) |
|---|---|
| No `.sdlc/` | Set up this project (new / existing repo) · Something quick without the kit · Other |
| Active workflow | Resume "<workflow> step n/m" · Start something new · Change existing code · Other |
| Set up, nothing active | Start something new · Change existing code · Ship or document · Other |

Second level: **Start something new** → Feature from Jira / Ad-hoc feature / Spike. **Change existing code** → Bug fix /
Hotfix / Refactor. **Ship or document** → Prepare a release / Write docs / Onboard this repo again.

`/sdlc` opens the menu any time; `/sdlc status` prints where we are; `/sdlc abort` asks, then aborts.

## 5. Workflows as data

Example (`core/workflows/feature.json`, shortened):

```json
{
  "id": "feature", "title": "Build a feature", "inputs": {"source": ["jira", "adhoc"], "ticket": "optional"},
  "steps": [
    {"id": "intake", "title": "Pick up the work", "skills": ["requirement-tracking", "pr-and-jira-handoff"],
     "allowed": ["read", "edit:.sdlc/**"],
     "questions": ["What should change, for whom?"],
     "outputs": ["requirement"],
     "exit": [{"check": "requirement_exists"}, {"check": "acs_min", "n": 1}]},
    {"id": "plan", "title": "Plan, scope and scenarios", "skills": ["codebase-analysis", "planning-and-risk", "scenarios"],
     "allowed": ["read", "edit:.sdlc/**"],
     "exit": [{"check": "scope_set"}, {"check": "scenarios_cover_acs"}],
     "gates": [{"type": "risk-gate"}, {"type": "human-approve", "what": "ACs, scope and scenarios"}]},
    {"id": "tests", "title": "Write failing tests", "skills": ["test-first-implementation"],
     "allowed": ["read", "edit:tests", "edit:.sdlc/**", "run:tests"],
     "exit": [{"check": "sdlc", "args": ["scenarios", "{req}"]}, {"check": "tests_fail_first"}]},
    {"id": "build", "title": "Make them pass", "allowed": ["read", "edit:scope", "run:*", "git:commit"],
     "exit": [{"check": "command", "run": "{test_command}"}]},
    {"id": "verify", "title": "Verify", "skills": ["verification"], "agents": ["requirement-verifier"],
     "exit": [{"check": "all_acs_ticked"}, {"check": "handoff_updated"}, {"check": "docs_current", "when_changed": ["architecture", "conventions"]}]},
    {"id": "ship", "title": "Open the PR", "skills": ["pr-and-jira-handoff"],
     "gates": [{"type": "human-approve", "what": "open the PR", "skip_if": "autopilot"}],
     "exit": [{"check": "pr_open"}]}
  ]
}
```

**Engine commands** (all in `core/`): `sdlc workflow list | start <name> [--ticket KEY] | next | status [--json] | abort | resume`.
`next` runs the current step's exit checks and gates, prints what's missing, and only advances when all pass.
Exit codes keep v1 meanings: 0 advanced, 1 a check failed, 2 not ready, 3 human needed.

**State** (`.sdlc/state.json`, committed so it survives sessions and machines; per-session data is not stored):
```json
{"version": 2, "active": {"workflow": "feature", "step": "tests", "req": "AS-142", "started": "...",
 "history": [{"step": "plan", "done": "...", "gates": {"human-approve": {"by": "user", "answer": "Approve", "at": "..."}}}]}}
```

**Allowed actions** are enforced by the PreToolUse hook on top of v1's guards: `edit:.sdlc/**`, `edit:tests` (the
`test_globs`), `edit:scope` (requirement scope), `edit:docs`, `run:tests`, `git:commit`. Plan, interview and spike steps
allow no source edits.

**Gates**
- `human-approve`: Claude asks with AskUserQuestion. A PostToolUse hook on `AskUserQuestion` records the answer in
  `state.json` **(verify the answer shape in tool_response)**. Claude itself can't write approvals: PreToolUse denies
  any Bash or Edit that touches `state.json` or calls an approve command. `next` refuses until the approval exists.
- `risk-gate`: v1 `sdlc risk`. High tier needs a `human-approve` in the session or the Jira `ai-plan-approved`
  label (autopilot).
- Under autopilot (`-p`, nobody to ask), a `human-approve` gate becomes an escalation (exit 3), exactly like v1.

**Stop hook**: reuses the v1 Handoff check and adds "the current step's required outputs are missing". It tells Claude
what's missing; it never blocks twice in a row (`stop_hook_active`).

**v1 mapped onto workflows**: `/pick KEY` = `workflow start feature --ticket KEY` (Jira source; v1 `pick` / `risk` /
`escalate` / `ship` become the step actions). `/setup-project` = `workflow start onboard --from standards`.
`autopilot.sh` runs the same feature workflow headless.

## 6. Skills

| Skill | Workflows | From v1 |
|---|---|---|
| `workflow-router` (built as the `sdlc` skill, so `/sdlc` opens it) | all (menu, mapping a typed task, status line text) | new |
| `project-interview` | setup-new | new |
| `codebase-analysis` | onboard, feature, bugfix, refactor | new |
| `project-standards` | setup-new, onboard | `project-setup` |
| `requirement-tracking` | feature, bugfix, hotfix, refactor | `req-tracker` |
| `planning-and-risk` | feature, refactor, hotfix | from `ticket-autopilot` |
| `scenarios` | feature, bugfix | from `scenario-dev` |
| `test-first-implementation` | feature, bugfix, refactor | from `scenario-dev` |
| `verification` | all build workflows | from `ticket-autopilot` |
| `debugging-root-cause` | bugfix, hotfix | new |
| `safe-refactoring` | refactor | new |
| `spike-research` | spike | new |
| `documentation-writing` | docs + any step whose exit check is `docs_current` | new |
| `release-notes` | release | new |
| `pr-and-jira-handoff` | feature, bugfix, hotfix, release | from `ticket-autopilot` |
| `env-manager` | any | kept |

## 7. Workflows (steps; gates in bold)

| Workflow | Steps |
|---|---|
| setup-new | interview in batches (goal & users → stack & repos → architecture → envs → branching & PR → Jira → CI & tests → conventions → risky areas → DoD → workflow state committed or local) · generate docs · standards (`sdlc setup`) · **review docs** · commit on `chore/` branch |
| onboard | analyse codebase · ask only the gaps · generate docs · standards · **review docs** · commit |
| feature | intake (Jira or ad-hoc) · plan & scenarios **risk-gate, approve** · failing tests · build · verify · ship **approve** |
| bugfix | reproduce · root cause (no source edits) · failing test · fix · verify · ship |
| hotfix | reproduce · **approve fix plan** · fix on `hotfix/` from primary · verify · ship **approve** |
| refactor | analyse · characterisation tests · refactor in small steps (scenarios unchanged) · verify · update conventions/architecture docs · ship |
| spike | question & time-box · research (no source edits) · findings note or ADR · **review** |
| docs | scope · write · verify (links, "Last verified") · ship |
| release | collect merged requirements · release notes · version bump · **approve** · PR (tagging and publishing stay human) |

Generated docs carry `Last verified: YYYY-MM-DD`. `docs_current` fails when the diff touches paths mapped to a doc
(config `docs_map`, e.g. `src/db/** → architecture.md`) and that doc's date wasn't updated.

## 8. Tests and trial
`tests/` with stdlib `unittest`: workflow transitions, every gate, resume from `state.json`, every v1 guard, the new
step guards, Stop hook. Hooks are tested by piping fake hook JSON into `adapters/claude/hook.py`. End to end in a
throwaway repo with the mock Jira: setup-new, then one feature workflow; results in `docs/test-run.md`.

## 9. Phases (commit after each)
1. inventory + design ← **here, waiting for your review**
2. plugin skeleton, v1 ported unchanged, `bin/sdlc`, marketplace; spike the (verify) items
3. state + engine + router + `/sdlc`
4. setup workflows
5. feature, bugfix, resume
6. hotfix, refactor, spike, docs, release
7. tests, end-to-end run, user guide

## 10. Open questions
1. **Mock Jira:** it isn't in the kit folder. Where is it? If it's gone, I'll write a small stdlib one in `tests/`.
2. **Approvals:** OK that a human-approve gate only counts when you answer the question menu (Claude can't approve for you)?
3. **`state.json` committed or gitignored?** Decided: the setup workflow asks the user per project (`state_tracking: committed | local` in `.sdlc/config.json`). Default offered: committed, so another machine can resume; local keeps PRs cleaner.
4. **Main-session agent:** decided: no. Sessions stay normal Claude; guidance comes from `/sdlc`, step cards and hooks.
5. **Release workflow:** decided: stops at the PR with notes and version bump; tagging and publishing stay with a human.

## 11. Token usage per workflow (added 2026-10-17)

Goal: know how many tokens (and roughly what cost) each workflow, step and requirement used.

**Reviewed: `DEEPAKBISHT2003/telemetry-agent` v0.1.2** (stdlib Python, ~4,300 lines, MIT). Well built: privacy-first
(metadata only), append-only daily JSONL, deterministic event ids, cursor-based ingestion, git correlation.
But it only reads **Google Antigravity** (its SQLite state and Antigravity hooks); it has no Claude Code source, and the
README mentions 121 tests that aren't in the repo. It also runs as a separate daemon with its own install.

**Options**
1. **Built into the plugin (recommended now).** The Stop, SubagentStop and SessionEnd hooks already run; they read the
   session transcript (`transcript_path` in the hook input) from a saved offset, sum the per-message token usage
   (input, output, cache write, cache read) by model, and tag it with the active workflow, step and requirement from
   `state.json`. Written to `.sdlc/usage/<REQ>.jsonl`. Headless autopilot runs also record the totals Claude prints
   with `--output-format json`. `sdlc usage [REQ|--workflow feature|--since 7d]` reports it; `/sdlc status` shows the
   current workflow's total. Cost is computed from a price table in `.sdlc/config.json`, or left empty, like the
   intern's tool does. Small, stdlib, and the only option that knows *which step* spent the tokens.
2. **Extend the intern's agent** with a Claude Code source that reads `~/.claude/projects/**/*.jsonl`. Gives one
   cross-tool view (Antigravity + Claude) per developer, but no workflow/step attribution unless it also reads our
   usage files, and it adds a daemon to install.
3. **Claude Code's built-in OpenTelemetry** (token and cost metrics) sent to a collector such as Grafana. Official and
   team-wide, but needs a metrics backend, must be turned on in each user's settings (a plugin can't set env), and
   can't tell workflow steps apart.

**Plan:** do option 1 in phase 3, writing events in the same shape as telemetry-agent's (`event_type`, UTC
`timestamp`, `session_id`, `model`, token fields, `repository`, `branch`, plus `workflow`, `step`, `req`). Then the
intern's agent can later ingest `.sdlc/usage/` as one more source (option 2) for a team dashboard, without changing
the plugin. Checked in phase 2: assistant entries in the transcript carry `message.usage` with `input_tokens`,
`output_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens` and `message.model`; entries repeat per
content block, so totals are de-duplicated by `message.id`.

## 12. What an approval is based on (draft, open for Chandan's input)

Every gate in a workflow file declares **what the approver is shown**, **what they should check**, and **when the gate
applies at all**. Claude fills the packet from real data (the requirement file, `sdlc risk`, test output, the diff), not
from its own summary, and the menu offers: Approve · Change something (free text) · Reject / stop.

| Gate | Shown to you (the packet) | You check | Applies when |
|---|---|---|---|
| Requirement & plan (feature, bugfix) | ACs, scope and protected paths, scenarios, risk tier and *which files* made it that tier, open questions | Is this what was asked? Is anything missing or too broad? | Medium and high risk (low risk: recorded as auto-approved) |
| Hotfix plan | Root cause with evidence, the one-line fix, blast radius, rollback | Is the cause proven? Is the fix minimal? | Always |
| Generated project docs (setup) | Each doc's summary, anything Claude inferred vs. was told | Are the facts right? | Always |
| Ship / open PR | ACs with verified evidence, test/lint/build results, diff stats, files outside scope, new env keys, token usage | Is it really done? Anything risky to flag for review? | High risk, hotfix, release; otherwise auto with the packet in the PR body |
| Release | Included requirements, notes, version bump | Right contents and version? | Always |

Risk tiers come from `autopilot.risk_high/medium` in `.sdlc/config.json`, set during setup, so *you* decide which
paths are risky once per project and the gates follow from that.

## 13. Workspace mode: several repos as one project (decided 2026-10-17, built after phase 3)

Chandan's projects are separate git repos (e.g. 4 microservices, frontend + backend) that should be worked as one
project, so one ticket can change frontend and backend together. `.sdlc/` lives in the parent folder; its config lists
each repo (folder, primary branch, test/lint/build commands, risk globs). A requirement names the repos it touches and
scopes are prefixed with the repo folder. `sdlc start` creates the same branch in each touched repo; guards resolve the
repo of each edited file or Bash command (`cd x && ...`, `git -C x`) and check that repo's branch (today a plain
`git push`/`git commit` inside a child repo isn't caught, because the parent has no branch); exit checks run each
touched repo's commands; `ship` opens one PR per repo, cross-linked, and lists all of them in Jira. Monorepos keep
working as today and later get per-folder commands.

## 14. Project manager: a separate plugin (decided 2026-10-18)

Chandan asked for a project manager that keeps track of people and what they do, starts by adding people to their
teams, creates and assigns Jira tickets, guides people, and emails weekly progress. It must be **separate from the
SDLC plugin**, built from its own skills. It lives in `pm/` as its own plugin (`pm@appzlogic`, same marketplace),
installed on its own; see `pm/docs/design.md`. The SDLC plugin only records who did what, which any reader can use:
log and usage events carry the runner's git `user.email`, and a requirement gets `owner:` (the starter's email, or
the Jira assignee id on pick). SDLC hooks stay out of a session started as another plugin's agent (`agent_type`).

## 15. UI change workflow (0.10.0, 2026-10-22)

Chandan asked why the menu had no UI option. Added `ui` (menu group "new", "Build or change a screen"): intake asks
which screens, the design to match and the sizes; **design** writes `.sdlc/ui/<REQ>.md` (screens, states, sizes,
routes, components reused, accessibility) and always asks for approval outside autopilot; tests and build as in
Feature; **look** starts the app and saves a screenshot per screen, state and size to `.sdlc/ui/<REQ>/` (new
`files_min` check), then asks the user to approve them; verify and ship as in Feature, with the screenshots committed
so they show in the PR. Skill `ui-work` says how (Playwright CLI, an e2e test, a browser tool, or simulator
screenshots for mobile).

## 16. Dashboard (0.11.0, 2026-10-22)

Chandan picked "both" for the UI question: the UI workflow (§15) and a visual dashboard. `sdlc dashboard`
(core/dashboard.py, `/sdlc:dashboard`) renders one self-contained HTML page from `.sdlc/` (requirements, state.json
running and finished workflows with approvals, the change log, usage events). No external scripts, light and dark,
phone width. Default writes `.sdlc/dashboard.html` (gitignored); `--serve` binds 127.0.0.1 only, rebuilds per request
and refreshes every 15 s, with `/data.json` for the raw data. Read-only: it never changes state.

## 17. Pre-start pack (0.12.0, 2026-10-31)

Chandan's direction: generate a project's context once with Claude, then work with his own local assistant (small
models: Qwen2.5-Coder, DeepSeek-Coder-V2-Lite, Llama 3.1 8B; plan in the Claude Doc "Local AI coding setup: plan").
`core/pack.py` (`sdlc prepare ...`, stdlib only) adds: scan with an ignore proposal (loose root scripts nothing
imports), chunking per function/class method/Express route/Prisma model (Python via ast, JS/TS via line patterns,
other files in 60-line windows, max 120 lines a chunk), an import graph, a SQLite index with FTS5 keywords and
vectors (hash embeddings by default; `ollama:MODEL` or `openai:URL#MODEL` for real embedding models), hybrid search
(symbol + keyword + vector, reciprocal rank fusion, ranked by each file's best chunk), file cards with a source hash
so code changes mark them stale, a token-budgeted context builder with a 3-file quick mode, a self-test, and
`status --check` for workflow exit checks. Workflow `prepare` (menu: Ship or document) has Claude write the pack
with skill `project-pack`; gates on the scope (ignore lists) and on the finished pack. `edit:sdlc` now also covers
`<repo>/.sdlc/` in a workspace.

## 18. Any AI tool (0.13.0, 2026-12-02)

Chandan: the standards must hold for Codex, Antigravity, Cursor and others, not only Claude. The core (`sdlc` and
`.sdlc/`) never depended on Claude; what did was enforcement, which lived only in Claude Code hooks. `core/neutral.py`
moves it to places every tool passes through. `sdlc rules` writes a marked block into `AGENTS.md` (or any rules file).
`sdlc hooks install` writes `pre-commit` and `pre-push` hooks (an existing hook is kept as `<hook>.local` and run
first) that call `sdlc guard commit|push`: staged `.env` files, protected branch, active requirement, scope and
protected globs, honouring `mode` (warn passes with warnings; git hooks cannot ask, so `ask` blocks). Denials are
logged as `guard_denied` events with the rule. `sdlc ci install` writes `.github/workflows/sdlc-pr.yml` and copies the
checker into `.github/sdlc/` because CI cannot reach the plugin; in a workspace it also writes the repo's merged
config there. `sdlc check-pr` checks ticket, acceptance criteria, scope, tests and env files, reading the requirement
from `.sdlc/` or, failing that, from the PR body (`sdlc ship` now adds a `## Scope` section), and counts commits by
`Agent:` trailer. The optional review job runs `anthropics/claude-code-action@v1` and
`anthropics/claude-code-security-review` when `ANTHROPIC_API_KEY` is set; it is a starting point the team can swap.
Every change event gets `agent` (SDLC_AGENT, else `claude-code` when CLAUDECODE=1, else `cli`); usage events get
`agent: claude-code`. Plan: the Claude Doc "SDLC plugin: effectiveness measurement and rollout plan".

## 19. Review after ship, a shorter menu, and telemetry (0.13.0, part 2)

Review: Feature, Bugfix and Hotfix get a last step, `review`, after `ship`. It loads the `pr-review` skill, which uses
Claude Code's built-in `/code-review --comment` (and `/security-review` for medium or high risk) rather than a review
of our own, fixes important in-scope findings for at most 2 rounds (re-pushing through `sdlc ship`, which already
updates an open PR), and records counts with `sdlc review record` in `.sdlc/reviews/<REQ>.json`. The exit check
`review_recorded` passes when every important finding is fixed or the record carries a `--waive` reason, so a step
can always finish honestly. Merging stays with people.

Menu: groups are now `new` (Feature), `change` (Bugfix, Hotfix) and `extras` ("More workflows": UI, Refactor, Spike,
Docs, Release, Onboard, Prepare). Nothing was removed; the first menu shows only what teams use daily. Extras holds
more than four, so the menu skill pages it (three that fit plus "Show the others").

Telemetry, to measure the plan's metrics without new tools: `prompt` events (length only), `step_check_failed` with
an attempt count (also `failed_checks` in the run's state), gate `asked_at` (set by the PreToolUse hook when the
question is shown) and `wait_s` on the approval plus a `gate_answered` event, Claude-hook denials logged as
`guard_denied` with `source: claude-hook` and a rule, `plugin_version` on every event, a built-in API price table
(`usage.DEFAULT_PRICING`, overridable per project), and the work branch from the requirement's repo in a workspace.

## 20. Written test cases (0.14.0, 2026-12-02)

Chandan: the process needs an explicit step for writing test cases. Automated tests per scenario already existed;
what was missing was a written list a reviewer or QA can check before any code. New step `testcases` ("Write test
cases") in Feature and UI change (after plan or design), Bugfix (after root cause) and Hotfix (after reproduce),
with the `test-cases` skill and `core/testcases.py`. The file is `.sdlc/testcases/<REQ>.md`, a Markdown table
(ID, Criterion, Type, Steps, Expected result, Automated test) so it reads well on GitHub and in the PR. One
`check()` is shared by the exit check `testcases_written`, `sdlc ship` and the CI PR check (which reads the
`## Test cases` section of the PR body when `.sdlc/` is not in the repo), so the rule is the same in every tool. It
requires every acceptance criterion to be covered, no empty steps or expected results, and one negative, edge or
regression case. The step has a human gate for medium and high risk in Feature and UI change. Config:
`require_test_cases`, `require_negative_test_case`; not required for docs, chore, spike, release or refactor.

The review step checks the PR against the requirement as well as for bugs: `sdlc review context <REQ>` prints the
criteria, scenarios with their tests, test cases and scope for the reviewer, the pr-review skill posts a "Test case |
Implemented | Test asserts it" table, and the CI review prompt does the same from the PR description. A gap is an
important finding, so the review step can't finish until it is fixed or waived with a reason.

## 21. Skills for Codex, Antigravity and Cursor (0.15.0, 2026-12-09)

Chandan wanted the skill set usable in other tools, not only Claude Code. Checked 2026-12-09: Codex reads Agent Skills
from `.agents/skills` (repo, parent folders) and `~/.agents/skills`; Antigravity from `.agents/skills` (legacy
`.agent/skills`) and `~/.gemini/config/skills`; Cursor from `.agents/skills`, `.cursor/skills` and the same in `~`. All
use `SKILL.md` with `name` and `description` (Cursor requires the name to match the folder). So there is one format
and two folders per user, and one folder per repo.

`core/portable.py` (copied to `pm/core/` by the sync tool) builds the skills at install time instead of keeping a
second copy in git: Claude skills, the analyst and verifier agents (as skills that say to run as a subagent where the
tool has them, else as a separate pass), and the commands (`sdlc-pick`, `sdlc-dashboard`, `sdlc-setup-project`). It
rewrites what only Claude has (AskUserQuestion, `$ARGUMENTS`, slash commands, hook sentences) and appends an
"Outside Claude Code" section to the entry skills (`sdlc`, `pm-manager`). Names get an `sdlc-` or `pm-` prefix so they
can't clash in a shared folder; SDLC and PM stay separate commands, folder markers and uninstalls. Generated folders
carry `.agent-skills.json`, so install and uninstall touch only their own. User scope also writes a `sdlc`/`pm`
launcher in `~/.local/bin` (never over a file it didn't write); project scope names no local path.

What hooks did, other tools can't, so: the card is fetched with `sdlc workflow card` each reply (skill rule);
enforcement is the git hooks and PR check from section 18; and gates get `sdlc workflow approve [GATE] [--reject]`,
which reads the answer from `/dev/tty` and refuses without a terminal on stdin (AI tools run commands without one),
records `via: terminal`, and is denied to Claude by the PreToolUse hook. It is weaker than the Claude hook, since a
tool that runs commands in a real terminal could type the word; the skills forbid it and the record shows how each
gate was answered. Token usage stays Claude-only (it reads transcripts).

Gemini CLI (added the same day) reads `~/.agents/skills` and `.agents/skills` as aliases of its own `.gemini/skills`,
so `--tool gemini` uses the Codex folder; it reads `GEMINI.md`, so `sdlc rules --file GEMINI.md` gives it the rules.
