# SDLC plugin: user guide

The plugin turns Claude Code into a guided engineering workflow. You pick what you want to do from a menu, and
Claude works through that workflow one step at a time: it asks you what it needs, writes the code test-first inside
an agreed scope, verifies it, and opens the pull request. Hooks block anything a step doesn't allow, and approvals
count only when **you** answer the question.

- [Install](#install)
- [Share it with your team](#share-it-with-your-team)
- [First use in a repo](#first-use-in-a-repo)
- [Everyday use](#everyday-use)
- [The workflows](#the-workflows)
- [Approvals and risk](#approvals-and-risk)
- [Jira and autopilot](#jira-and-autopilot)
- [Several repos as one project](#several-repos-as-one-project)
- [Any AI tool](#any-ai-tool)
- [Project docs](#project-docs)
- [Dashboard](#dashboard)
- [Token usage](#token-usage)
- [Command reference](#command-reference)
- [Troubleshooting](#troubleshooting)

## Install

Needs Claude Code and Python 3 (standard library only). For PRs, the GitHub CLI (`gh`) signed in.

```bash
# one session
claude --plugin-dir ~/projects/appzlogic/sdlc-plugin

# or install it (inside Claude Code)
/plugin marketplace add ~/projects/appzlogic/sdlc-plugin
/plugin install sdlc@appzlogic
```

While the plugin is on, the `sdlc` command is on Claude's PATH. In a repo without `.sdlc/` the plugin only guards
`.env` files and otherwise does nothing.

If a repo used the old copy-in kit (`install.sh`), run `sdlc migrate` there once, or every guard runs twice.

## Share it with your team

Shareable guide: [SDLC Plugin: User Guide](https://claude.ai/code/artifact/83eac55f-2393-406a-bd17-6acd734bac24). The project manager is a separate plugin in the same marketplace (`/plugin install pm@appzlogic`); see `pm/README.md`.

**Through GitHub (recommended, updates reach everyone).** Push this repo once to a private repo in your GitHub
organization:

```bash
cd ~/projects/appzlogic/sdlc-plugin
git remote add origin git@github.com:appzlogic/sdlc-plugin.git   # create the empty repo on GitHub first
git push -u origin main
```

Teammates with read access install it inside Claude Code:

```
/plugin marketplace add appzlogic/sdlc-plugin
/plugin install sdlc@appzlogic
```

To ship an update: bump `version` in `.claude-plugin/plugin.json` and `marketplace.json`, push, and teammates run
`/plugin marketplace update appzlogic` and restart Claude Code.

**As a zip.** `git archive --format=zip --prefix=sdlc-plugin/ -o sdlc-plugin.zip main` makes a clean copy. The
receiver unzips it (e.g. to `~/tools/sdlc-plugin`) and runs `/plugin marketplace add ~/tools/sdlc-plugin` then
`/plugin install sdlc@appzlogic`. Updates mean sending a new zip.

**To get everyone started in a project**, one person runs `/sdlc` setup there and commits `.sdlc/`. Each person keeps their own `JIRA_EMAIL` and `JIRA_API_TOKEN` in their shell profile.

## First use in a repo

Open Claude Code in the repo and type `/sdlc`. It offers to set the repo up:

- **Onboard** (the repo has code): Claude reads the code first, writes what it finds into the project docs with
  file references, then asks you only what the code can't tell it.
- **Setup** (new or nearly empty project): Claude interviews you about goal, users, stack, environments, risky areas
  and conventions.

Both ask the questions in small batches, then:

1. ask whether the folder is one repo or several, and whether workflow state is committed with the project
   (recommended, so another machine can resume) or kept on your machine;
2. write `CLAUDE.md` and the project docs (`.sdlc/project.md`, `architecture.md`, `conventions.md`,
   `testing.md`, `glossary.md`, `decisions/`);
3. propose the standards (branches, commit and PR rules, checks, Jira, approval gates) and write them with
   `sdlc setup`: `.sdlc/config.json`, `.github/pull_request_template.md`, `.github/workflows/ci.yml`,
   `docs/WORKFLOW.md`;
4. show you everything and ask for approval;
5. commit on a `chore/sdlc-setup` branch and list what only you can do: Jira credentials in your shell profile
   (`JIRA_EMAIL`, `JIRA_API_TOKEN`, never in the repo), branch protection, Jira labels `ai-ready` and
   `ai-plan-approved`, and the PR.

`/sdlc:setup-project` re-runs only the standards step.

## Everyday use

| You type | What happens |
|---|---|
| `/sdlc` | The menu: **Resume** (if something is running), **Build a feature**, **Fix a bug or hotfix**, **More workflows** (UI, refactor, spike, docs, release, onboard, prepare) |
| `/sdlc fix the login bug` | Claude maps the request to a workflow (here Bugfix) and confirms it with you |
| `/sdlc status` | Where you are, what the step still needs, open escalations and PRs in review |
| `/sdlc resume` | Continue the running workflow |
| `/sdlc abort` | Stop the running workflow (asks first) |
| `/sdlc:pick SHOP-12` | Take a Jira ticket through Feature (or Bugfix for a Bug) to a PR |

Every reply in a workflow starts with the position, e.g. `Feature, step 4 of 8: Write failing tests`. When a step's
work is done Claude runs `sdlc workflow next`, which checks the step's exit criteria and moves on, or lists what is
missing. Close the terminal mid-step and the next session picks up the same step.

Work started outside a workflow (before the plugin, or after an abort) shows up in the menu as **Continue**; Claude
starts the right workflow at the first step whose files say it isn't done (`--from auto`).

## The workflows

| Workflow | Steps (approvals in bold) | Use it for |
|---|---|---|
| Setup | layout, interview, conventions, standards, **review**, commit | a new project |
| Onboard | layout, analyse code, fill gaps, standards, **review**, commit | an existing repo |
| Feature | intake, plan (**approve** if risk is medium or higher), test cases (**approve** if medium or higher), failing tests, build, verify, ship (**approve** if high), review | new behaviour, from Jira or an idea |
| UI change | intake (screens, design, sizes), agree the screens and states (**approve**), test cases (**approve** if medium or higher), failing tests, build, check in a browser with a screenshot per screen, state and size (**approve**), verify, ship | new or changed screens; the screenshots are committed so reviewers see them |
| Bugfix | reproduce, root cause (no code edits; **approve** if high risk), test cases, failing regression test, fix, verify, ship, review | a bug |
| Hotfix | reproduce and cause (**approve fix plan**), test cases, fix on `hotfix/` from the production branch, verify, ship (**approve**), review | urgent production fix; PR goes to the production branch |
| Refactor | analyse (**approve** if medium+), characterisation tests, refactor (tests read-only), verify, update docs, ship | structure changes, same behaviour |
| Spike | frame the question, research (no production code), recommend, **review** | research and comparisons; ends in findings and optionally an ADR |
| Docs | scope readers, write, check links and dates, ship | READMEs, guides, project docs |
| Release | collect changes, write notes, bump version, **approve**, PR | a release; merging, tagging and publishing stay with you |
| Prepare | scan and choose files (**approve**), facts from code, a card per file, module summaries and project docs, recipes, index and self-test, **review**, commit | making a project ready for a small local coding model (the pre-start pack) |

Feature, Bugfix, Hotfix and UI change have a **Write test cases** step before any test code (the test-cases
skill). `sdlc testcases new ID` writes `.sdlc/testcases/ID.md`, a table with one row per test case: the acceptance
criterion it proves, its type (positive, negative, edge or regression), the steps, the expected result, and the
scenario or test that automates it (or `manual`). `sdlc testcases check ID` must pass: every criterion has a case,
no empty steps or expected results, and at least one negative, edge or regression case. For medium or high risk the
table needs your approval. The next step writes the automated tests from it. `sdlc ship` blocks without valid test
cases and puts the table in the PR description, and the CI PR check checks it there too, whatever tool wrote the
code. Turn it off per project with `"require_test_cases": false` (or `"require_negative_test_case": false`) in
`.sdlc/config.json`; docs, chore, spike, release and refactor requirements don't need it.

Feature, Bugfix and Hotfix end with a **review** step after the PR is open (the pr-review skill): Claude runs the
built-in `/code-review --comment` on the PR, checking it against the ticket first (`sdlc review context REQ`
prints the criteria, scenarios and test cases; every test case must be implemented and asserted by a test, and
the coverage table goes on the PR),, and `/security-review` when the risk is medium or high, fixes the
important findings inside scope (at most 2 rounds, re-pushing with `sdlc ship`), and records the result with
`sdlc review record REQ --found N --important N --fixed N --rounds N`. The step finishes when every important finding
is fixed, or `--waive "reason"` says why not; whatever is left is on the PR for the person who reviews and merges.
Feature, Bugfix and Hotfix are on the first menu; the other workflows are under **More workflows**.

What each step may touch is enforced: in a plan step Claude can only edit `.sdlc/` files; in a build step only the
requirement's scope and tests; in a refactor step the tests are read-only. A blocked edit tells Claude why.

Every change belongs to a requirement in `.sdlc/requirements/` (a Jira key or `REQ-001`), with acceptance
criteria, `scope:` (files it may change), `protected:` (files it must not), and Gherkin scenarios in
`.sdlc/scenarios/`. Each scenario needs a test that names it (`SHOP-12:S1`).

## Approvals and risk

An approval is an answer you give to a question with the options **Approve**, **Change something** and
**Reject**. Claude shows the facts (criteria, scope, scenarios, risk tier and the files behind it, test results)
taken from the files and command output. Claude cannot approve for you: the hooks reject a question with a
pre-filled answer, block edits to `.sdlc/state.json`, and block setting `plan_approved` in a requirement.

Risk tiers come from path globs in `.sdlc/config.json` (`autopilot.risk_high`, `risk_medium`); tune them for your
codebase during setup. `sdlc risk <ID>` shows the tier and the files that caused it. High-risk work needs your
approval (or the Jira label `ai-plan-approved`) before code and again at ship.

Some things Claude never does: merge PRs, push to protected branches, force-push, read `.env` files (it uses
`sdlc env list|check|set` instead), run production migrations, tag or publish releases.

## Jira and autopilot

Set `JIRA_EMAIL` and `JIRA_API_TOKEN` in your shell profile, then `sdlc jira check`. Tickets labelled `ai-ready`
are listed by `sdlc jira next`.

- `/sdlc:pick SHOP-12` reads the ticket (description, acceptance criteria, comments), makes the requirement and
  branch (`feature/` or `fix/` from the issue type), moves the ticket to In Progress, and runs the workflow. A ticket
  without usable acceptance criteria is not started: Claude proposes criteria as a Jira comment and stops.
- `sdlc-autopilot SHOP-12` (or `next`) does the same with no one watching. Questions can't be asked there, so
  medium-risk plans go ahead, high-risk ones are escalated to Jira (`ai-plan-approved` label needed), and the run
  log is kept in `.sdlc/runs/`.
- At ship the PR link is commented on the ticket and it moves to In Review. When Claude is stuck it comments the
  question and moves the ticket to Blocked (`sdlc escalate`).

## Several repos as one project

For a frontend and backend (or several services) in separate git repos under one parent folder, open Claude Code
in the parent folder and set up there. Setup finds the child repos and asks for each one's branch and commands
(`sdlc workspace add api api --primary main --test-cmd "npm test"`). A requirement's scope names the repos
(`api/src/**`, `web/src/**`): starting it makes the same branch in each, checks run per repo, and ship opens one PR
per repo, linked to each other. Releases run per repo.

## Any AI tool

People on the team may use Claude Code, Codex, Antigravity, Cursor or no AI at all. The same rules apply to all of
them because they are checked where every tool passes through:

| Layer | Command | What it checks |
|---|---|---|
| Rules file | `sdlc rules` (`--file PATH` for another tool's rules file) | Writes the team standards into `AGENTS.md`, between markers, so running it again only updates that block |
| Git hooks | `sdlc hooks install\|status\|uninstall` | Before a commit: no `.env` secrets, not on a protected branch, an active requirement, files inside its scope and none of its protected files. Before a push: not to a protected branch. A hook you already had keeps running first (saved as `<hook>.local`) |
| PR check in CI | `sdlc ci install [--review claude\|none]` | Adds `.github/workflows/sdlc-pr.yml` and a copy of the checker in `.github/sdlc/`. Each PR is checked for the ticket, ticked acceptance criteria, scope, a changed test and env files, and the result goes in the job summary |
| Automated review | part of `sdlc ci install` | A code review and a security review comment on the PR before a person reviews it. Needs the `ANTHROPIC_API_KEY` repository secret; without it the steps are skipped |

The PR check finds the requirement in `.sdlc/requirements/`, or, in a workspace whose `.sdlc/` sits in the parent
folder, in the PR description that `sdlc ship` writes (ticket, acceptance criteria and scope). Run it locally with
`sdlc check-pr --base origin/main`.

In a workspace, `sdlc hooks install` and `sdlc ci install` act on every repo. `mode` in `.sdlc/config.json` applies
here too: `warn` lets commits and PRs through with warnings, `off` turns the scope rules off (secrets stay blocked).

Change events record which tool did the work in `agent` (from `SDLC_AGENT`, or `claude-code` inside Claude Code),
and the PR check counts commits by their `Agent:` trailer, so reports can compare tools.

**The skills in other tools.** `sdlc skills install` writes this plugin's skills as Agent Skills for Codex
(`~/.agents/skills`), Cursor (the same folder) and Antigravity (`~/.gemini/config/skills`); `--scope project` writes
them to the repo's `.agents/skills/` for the whole team. There, approvals come from `sdlc workflow approve` in your own
terminal instead of Claude's question box. See [other-tools.md](other-tools.md).

## Project docs

`CLAUDE.md` and the `.sdlc/*.md` docs are what Claude reads first in every session, so they stay current:

- each has a `Last verified: YYYY-MM-DD` line; `sdlc docs touch <doc>` re-dates it;
- `sdlc docs check` lists missing docs and sections still at TODO;
- `docs_map` in `.sdlc/config.json` ties code paths to docs (`"architecture.md": ["src/routes/**"]`). A feature,
  bugfix or refactor that changes those paths can't pass verify until the doc is updated and re-dated.

## Dashboard

`/sdlc:dashboard` (or `/sdlc dashboard`) opens a web page for the project: counts of requirements by status, the
running workflow with each step and the ones that need your approval, anything blocked, every requirement with its
criteria, tested scenarios, risk, owner, branch and PR, the approvals you gave, finished workflows, token use per day,
requirement and workflow, and recent activity. It is built from `.sdlc/` only and works in light and dark mode and on
a phone.

```bash
sdlc dashboard --open            # writes .sdlc/dashboard.html (kept out of git) and opens it
sdlc dashboard --serve --open    # http://127.0.0.1:8765/, rebuilt on every load, refreshes every 15 seconds
```

The served page is only reachable from your own machine. `/data.json` on the same address gives the same data as JSON.

## Pre-start pack (local assistant)

The Prepare workflow has Claude read the project once and write a **pre-start pack**, so a small local model
(Qwen2.5-Coder, DeepSeek-Coder-V2-Lite, Llama 3.1 8B) can work on it later without reading everything. Claude only
writes inside `.sdlc/`; it never changes code. The pack:

- `.sdlc/pack/files/<path>.md`: one card per source file: purpose, every function with its line range and one line
  on what it does, what it imports, what uses it, its tests and its risk tier.
- `.sdlc/pack/modules/<folder>.md`, `.sdlc/pack/contracts/api.md` (every endpoint and who calls it),
  `.sdlc/data-model.md`, `.sdlc/pack/recipes/*.md` (step-by-step common jobs), `.sdlc/pack/mismatches.md` (where
  old docs disagree with the code), `.sdlc/pack/selftest.md` (10 questions with the files that answer them).
- `.sdlc/pack/index/`: the search index (code chunks per function, keyword index, vectors). Local, git-ignored,
  rebuilt in seconds.

```bash
sdlc prepare scan --write-ignore      # what gets indexed; proposes .sdlc/pack/ignore (loose scripts, big files)
sdlc prepare index                    # build or update the index (default embeddings need no model)
sdlc prepare index --embed ollama:nomic-embed-text   # or openai:http://localhost:8080#model for llama-server
sdlc prepare search "where is the invoice email sent"  # symbol + keyword + vector search, ranked by file
sdlc prepare cards --missing          # files without a card; `sdlc prepare card PATH --write` makes the skeleton
sdlc prepare context "add GSTIN to the invoice email" --budget 8000   # the context a local model gets
sdlc prepare context "fix it" --files src/a.js src/b.js              # quick mode: at most 3 files, no pack needed
sdlc prepare status                   # cards done, stale or missing, index age, self-test score
sdlc prepare update                   # after a pull: re-index changed files, list the cards they made stale
```

Search runs three ways and merges them: function and route names, keywords (exact words like `GSTIN`), and
vectors (meaning). Cards are searched too, so a plain-English question finds the file whose card describes it.
Secrets that look like keys, tokens or passwords are masked before anything is embedded or put in a context.

## Token usage

Token use is recorded per workflow step from Claude Code's own transcript, in `.sdlc/usage/`:

```bash
sdlc usage SHOP-12            # one requirement, by step
sdlc usage --by workflow      # also: step, req, model, day; --since 7; --json
```

Cost is estimated from Claude API list prices built into the plugin (checked 2026-12; a subscription bills
differently). Override or add models under `pricing` in `.sdlc/config.json`, per million tokens; the longest matching
model prefix wins: `{"claude-opus-5-5": {"input": 4, "output": 20, "cache_write": 5, "cache_read": 0.2}}`. The events
use the same fields as the team's telemetry agent, so it can ingest them.

### What else is measured

Events in `.sdlc/changelog/<REQ>.jsonl` carry `agent`, `plugin_version` and the work branch (in a workspace, the
branch of the requirement's repo). Besides edits, the plugin logs:

| Event | When | Tells you |
|---|---|---|
| `prompt` | every message you send in Claude Code (length only, never the text) | how much steering a step needed |
| `step_check_failed` | `sdlc workflow next` finds missing exit criteria | rework the checks caught, per step (`attempt` counts) |
| `gate_answered` | you answer an approval question (`wait_s` from when it was asked) | how long work waits for a person |
| `guard_denied` | a Claude hook (`source: claude-hook`) or git hook (`source: git`) blocks something, with the `rule` | what the guards stop |
| `review_recorded` | `sdlc review record` | review findings and fixes per PR |

## Command reference

`sdlc` runs from the repo root (Claude runs these for you; you can too).

| Command | What it does |
|---|---|
| `sdlc workflow list\|start NAME\|next\|status\|resume\|abort` | the workflow engine (`start --ticket KEY`, `--from STEP\|auto`) |
| `sdlc workflow approve [GATE] [--reject] [--reason TEXT]` | answer a gate yourself, at your own terminal (for tools without Claude's question box) |
| `sdlc skills install\|status\|uninstall\|export DIR` | the skills for Codex, Antigravity and Cursor (`--tool`, `--scope user\|project`) |
| `sdlc new "title" --type feature\|bug\|hotfix\|refactor\|spike\|docs\|chore` | new requirement |
| `sdlc start ID [--branch]` · `sdlc check ID AC1` · `sdlc done ID` | work on a requirement |
| `sdlc list` · `sdlc status` · `sdlc log ID` · `sdlc analyze` | what's open, what changed, what's outside any scope |
| `sdlc scenarios ID` · `sdlc risk ID` | scenario test coverage, risk tier |
| `sdlc pick KEY` · `sdlc jira check\|next\|get` · `sdlc escalate ID` · `sdlc ship ID [--dry-run]` | Jira and PRs |
| `sdlc setup ...` · `sdlc docs init\|check\|touch` · `sdlc workspace ...` | project standards, docs, workspaces |
| `sdlc release collect\|prepare X.Y.Z` | release notes and version bump |
| `sdlc env list\|check\|diff\|set\|use` | `.env` files without showing values |
| `sdlc testcases new\|check\|show ID` | written test cases for a requirement (`.sdlc/testcases/ID.md`) |
| `sdlc review record\|show ID` | the review after ship: findings, important, fixed, rounds, or `--waive` |
| `sdlc usage` · `sdlc migrate` | token use; move from the old install |
| `sdlc dashboard [--serve] [--open]` | the project in a web page |
| `sdlc rules` · `sdlc hooks install\|status\|uninstall` · `sdlc ci install` · `sdlc check-pr --base REF` | the same rules for any AI tool: rules file, git hooks, PR check |
| `sdlc prepare scan\|index\|search\|cards\|card\|context\|selftest\|status\|update` | the pre-start pack for a local assistant |

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| "editing X is not part of this step" | The step doesn't allow that file. Finish the step (`sdlc workflow next`) or tell Claude why the file must change now |
| "X is outside the scope of REQ-…" | Add the path to `scope:` with a reason under `## Decisions`, then rerun `sdlc risk` |
| `workflow next` exits 3 | An approval is pending: answer the question Claude asks (in other tools: `sdlc workflow approve` in your terminal) |
| "it failed, but no test for … shows in the output" | The test runner itself is broken; the new tests must fail by name before the code is written |
| `Unknown command: /pick` | Plugin commands are namespaced: use `/sdlc:pick` |
| Many permission prompts | Allow `Bash(sdlc:*)`, `Bash(git:*)` and your test commands in `.claude/settings.json`, or use auto mode |
| Everything is blocked in a repo you just cloned | `.sdlc/` exists but no requirement is active: run `/sdlc` |
