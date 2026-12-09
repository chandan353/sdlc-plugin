# SDLC plugin for Claude Code

Guided, workflow-based SDLC for Claude Code: every change belongs to a requirement with acceptance criteria, scope,
protected paths and Gherkin scenarios; hooks keep Claude inside them; a Jira ticket can be taken to a PR on autopilot.
Python 3 standard library only.

> Status: **0.15.0.** Type `/sdlc` for the workflow menu. Workflows: Setup, Onboard, Feature, UI change,
> Bugfix, Hotfix, Refactor, Spike, Docs, Release and Prepare (the pre-start pack for a local assistant). Read the [user guide](docs/user-guide.md); the end-to-end run
> is recorded in [docs/test-run.md](docs/test-run.md). Tests: `python3 -m unittest discover -s tests` (stdlib;
> `tests/mock_jira.py` stands in for Jira).
> See [docs/design.md](docs/design.md).

## Install

New machine? Start with [SETUP.md](SETUP.md).

```bash
# try it for one session
claude --plugin-dir ~/projects/appzlogic/sdlc-plugin

# or install it through the local marketplace (inside Claude Code)
/plugin marketplace add ~/projects/appzlogic/sdlc-plugin
/plugin install sdlc@appzlogic
```

Then, in a repo, type `/sdlc`. If the repo isn't set up it offers **Setup** (new project: an interview) or
**Onboard** (existing code: Claude analyses it first, then asks only what the code can't tell). Both write
`CLAUDE.md` and the project docs Claude reads every session (`.sdlc/project.md`, `architecture.md`,
`conventions.md`, `testing.md`, `glossary.md`, `decisions/`), each with a "Last verified" date, then the standards
(branches, PR template, CI, Jira), ask you to approve, and commit on a `chore/sdlc-setup` branch.
`sdlc docs check` shows what is still TODO; `/setup-project` re-runs only the standards step.
In a repo without `.sdlc/` the plugin only guards `.env` files and otherwise stays out of the way.

Docs stay current: map paths to docs in `.sdlc/config.json` (`"docs_map": {"architecture.md": ["src/routes/**"]}`)
and a feature that changes those paths can't pass verify until the doc is updated and `sdlc docs touch` re-dates it.

Moving a repo that used the old `install.sh`: run `sdlc migrate` there (or ask Claude to), otherwise every guard runs twice.

## Share it with your team

Shareable guide: [SDLC Plugin: User Guide](https://claude.ai/code/artifact/83eac55f-2393-406a-bd17-6acd734bac24). The same marketplace also has the separate project manager plugin (`/plugin install pm@appzlogic`, see [pm/README.md](pm/README.md) and the shareable [Project Manager Plugin: User Guide](https://claude.ai/code/artifact/bee96da0-2780-469f-bd23-5e41dc36c75f)).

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

## Use

- `/sdlc:dashboard` opens a web page with requirements, the running workflow, approvals and token use.
- `/sdlc` opens the menu; `/sdlc status` shows where you are; `/sdlc abort` stops the current workflow.
- A workflow runs one step at a time. Each step says which skills to use, what is allowed (hooks block the rest), and
  when it is done; `sdlc workflow next` checks that and moves on. Approvals only count when you answer the question.
- `/sdlc:pick AS-123` runs the Feature workflow on a Jira ticket (Bugfix for a Bug); `sdlc-autopilot AS-123` does the same
  headless, where approvals go through Jira (`sdlc escalate --plan`) because nobody can answer a question.
- Work started outside a workflow (before the plugin, or after an abort) shows up in the `/sdlc` menu as "Continue";
  `sdlc workflow start feature --ticket REQ-003 --from auto` picks it up at the first step its files say isn't done.
- Release: `sdlc release collect` groups what changed since the last tag and suggests the version;
  `sdlc release prepare X.Y.Z` bumps the version files and CHANGELOG on a release branch. The workflow stops at the
  PR: merging, tagging and publishing stay with you.
- Feature, Bugfix, Hotfix and UI change have a **Write test cases** step before the tests: a table in
  `.sdlc/testcases/<REQ>.md` (positive, negative and edge cases per acceptance criterion), checked by `sdlc ship`
  and the CI PR check.
- Feature, Bugfix and Hotfix end with a review step after the PR is open: the built-in `/code-review` (and
  `/security-review` for medium or high risk), fixes for important findings, and `sdlc review record`.
- `sdlc usage [REQ] [--by step|req|model|workflow|day]` shows tokens and estimated cost per workflow step (built-in
  API prices; override with `pricing` in `.sdlc/config.json`).

## Several repos as one project (workspace)

Open Claude Code in the parent folder that holds the repos (e.g. `shop/` with `api/` and `web/`) and run `sdlc init`:
it finds the child git repos. Set each repo's commands with
`sdlc workspace add api api --primary main --test-cmd "npm test"`. A requirement's scope names the repos
(`api/src/**`, `web/src/**`); `sdlc start <ID> --branch` makes the same branch in each, guards check the branch of the
repo a git command runs in, checks run per repo, and `sdlc ship` opens one PR per repo, linked to each other.

## Any AI tool, not only Claude

The rules also hold for Codex, Antigravity, Cursor or a developer working by hand: `sdlc rules` writes them into
`AGENTS.md`, `sdlc hooks install` adds git hooks that check every commit and push, and `sdlc ci install` adds a PR
check (plus an optional automated review) to GitHub Actions. The Claude hooks stay as the earliest check. See
"Any AI tool" in the [user guide](docs/user-guide.md#any-ai-tool).

The skills themselves also run there: `python3 core/sdlc.py skills install` puts them where Codex, Antigravity and
Cursor read Agent Skills (and `python3 pm/core/pm_cli.py skills install` the project manager's, separately). Gate
approvals then come from `sdlc workflow approve` in your own terminal. See [docs/other-tools.md](docs/other-tools.md).

## Layout

| Path | What |
|---|---|
| `core/portable.py` | `sdlc skills` / `pm skills`: the skills as Agent Skills for Codex, Antigravity and Cursor |
| `core/sdlc.py`, `core/workflow.py`, `core/usage.py`, `core/workflows/*.json` | IDE-neutral core: tracker CLI, guards, Jira, env manager, workflow engine, token usage, workflow definitions |
| `hooks/hooks.json` | Claude Code hooks: session context and step card, per-message step reminder, guards, change log, approvals, Stop check, token usage |
| `skills/`, `agents/`, `commands/` | Claude Code skills, the analyst and verifier agents, `/sdlc:pick` and `/sdlc:setup-project` |
| `pm/` | The separate project manager plugin (its own skills, agent, `pm` command); `tools/sync_pm_core.py` copies the core it reads `.sdlc/` with |
| `bin/sdlc`, `bin/sdlc-autopilot` | On Claude's PATH while the plugin is enabled |
| `tests/` | `python3 -m unittest discover -s tests` |
| `legacy/install.sh` | v1-style copy install for machines without plugin support |

Commands, data files and the autopilot flow are unchanged from v1; see the
[User Guide](https://claude.ai/artifact/AykethLnwqQSVsbDT2ptuH) until `docs/user-guide.md` is rewritten in phase 7.
