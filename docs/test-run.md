# End-to-end test run

Date: 2026-10-17. Plugin 0.8.0 (the fixes below are included). Claude Code 2.1.302, model Haiku 5.5, run
**interactively** in a terminal (tmux) so the menus and approval questions were real `AskUserQuestion` prompts.
A person's answers were typed by the tester; permission prompts for shell commands were approved as a user would.

## Setup

| Piece | What was used |
|---|---|
| Project | `shop-api`: a small Node app (`src/app.js` with an in-memory orders map, one `node --test` test), one commit on `main` |
| Remote | a local bare repo as `origin` (pushes are real git pushes) |
| GitHub | `tests/fake_gh` on the PATH: records `gh pr create` and returns a PR URL |
| Jira | `tests/mock_jira.py` on port 8765 with `tests/fixtures/jira_issues.json` (SHOP-1 story, SHOP-2 bug, SHOP-3 thin ticket); dummy `JIRA_API_TOKEN` |
| Plugin | `claude --plugin-dir <plugin> --permission-mode acceptEdits` |

## Part 1: onboard the repo (`/sdlc`)

| Step | What happened | Result |
|---|---|---|
| Menu | `/sdlc` saw no `.sdlc/` and asked "Set it up now?"; it chose **onboard** because the repo has code | ok |
| 1 Layout | Asked two questions in one prompt (one repo vs several; state committed vs local). Ran `sdlc docs init` | ok |
| 2 Analyse | Wrote architecture, conventions and testing from the code with file:line references; filled config commands (`npm test`, `npm run lint`) | ok |
| 3 Interview | Asked only the gaps in three batches: entry point, environments, database, money units (options), then goal, users, definition of done, risky areas, glossary (free text). Took a correction ("prices are whole units") and fixed the doc | ok |
| 4 Standards | Proposed the standards table, Jira (Cloud), gates; asked for the Jira URL and key instead of guessing; ran `sdlc setup`; added the money code to `risk_high` and filled `docs_map` | ok |
| 5 Review | Showed the facts and asked `[gate:onboard]`. **Change something** was answered first: Claude made the changes and asked again. Then **Approve** | ok, recorded `by: user` |
| 6 Commit | Created `chore/sdlc-setup`, committed, listed the human-only steps (Jira credentials, branch protection, labels, PR) | ok |

The tester then merged `chore/sdlc-setup` into `main` (the human's PR step).

## Part 2: Jira ticket to pull request (`/sdlc:pick SHOP-1`)

| Step | What happened | Result |
|---|---|---|
| Pick | Read the ticket from mock Jira (3 criteria found), saw it is a Story, started the **feature** workflow; Jira moved to *In Progress* with a comment | ok |
| 2 Plan | Noticed the ticket gives the free-shipping threshold but no fee, and **asked** instead of guessing (answer: 5). Wrote 5 scenarios including the 49/50 boundaries, scope `src/app.js` + test, risk **medium** | ok |
| Plan gate | Asked `[gate:plan]` with the criteria, scope, scenarios, decisions and risk; answered **Approve** | ok |
| 3 Tests | Branch `feature/SHOP-1-...`; tests `SHOP-1:S1..S5` failed by name before the code existed | ok |
| 4 Build | Implemented `GET /orders/:id/total`; tests green; commit `feat(orders): SHOP-1 ...` | ok |
| 5 Verify | Tests and lint, requirement-verifier agent, ticked AC1-AC3, updated architecture and testing docs and re-dated them (`docs_current`), wrote the Handoff | ok |
| 6 Ship | `sdlc ship` re-ran the checks, pushed the branch to `origin`, opened the PR (`gh pr create --base main --title "SHOP-1: ..."`), commented the PR link on Jira and moved it to *In Review* | ok |

Final state: `SHOP-1` in review in Jira with two comments, branch on the remote, PR body built from the requirement,
no workflow running, `.sdlc/` clean.

## Token use (`sdlc usage --by step`)

| Workflow / step | Total tokens | Output tokens |
|---|---|---|
| onboard / layout | 329.7k | 1.9k |
| onboard / analyze | 331.2k | 5.1k |
| onboard / interview | 673.2k | 7.7k |
| onboard / standards | 545.0k | 4.0k |
| onboard / review | 925.5k | 8.3k |
| onboard / commit | 495.9k | 1.8k |
| feature / intake | 139.9k | 0.6k |
| feature / plan | 646.6k | 8.8k |
| feature / tests | 339.2k | 2.6k |
| feature / build | 359.3k | 2.7k |
| feature / verify | 1.39M | 19.4k |
| feature / ship | 187.9k | 0.8k |
| outside a workflow | 528.9k | 2.2k |
| **total** | **6.89M** | |

More than 95% of the total is cache reads (the context re-read each turn), which are billed far below input
tokens. Verify is the most expensive step because it runs the verifier agent.

## Problems the run found, and what changed

| Found | Fix |
|---|---|
| Claude couldn't write CLAUDE.md's first line: the doc steps only allowed `.sdlc/**` | `edit:sdlc` now also covers `CLAUDE.md` |
| Generated `docs/WORKFLOW.md`, PR template and CI used `AS-123` / `campaign/genesis-preorder` examples (left over from the first project) | examples now use the project's Jira key and site; the campaign example is generic |
| PR template asked for "`build` passes" with no build command | it lists only the configured checks |
| `.sdlc/state.json` changed after the last commit (workflow finished), which blocked `git switch` | when a workflow completes on a work branch with committed state, the engine commits the bookkeeping |
| Bare `/pick` isn't recognised in an interactive session (it worked in `-p` mode) | docs and messages use `/sdlc:pick` (the legacy install keeps `/pick`) |

Each fix has a test in `tests/test_setup.py` (`TestFoundInLiveRun`).

## Known limits after this run

- 27 permission prompts across both workflows, mostly compound shell commands (`cd ... && git ...`). Allow
  `Bash(sdlc:*)`, `Bash(git:*)` and your test commands in `.claude/settings.json`, or use auto mode, for fewer prompts.
- The final bookkeeping commit lands after the push in `sdlc ship`, so it reaches the remote with the next push.
- GitHub itself was faked (`gh`), so PR creation against github.com, CI and branch protection were not exercised.

## Automated tests

`python3 -m unittest discover -s tests` runs 84 tests. They cover workflow transitions, every gate and guard, resume,
token usage, workspace mode, every workflow definition, and the Jira round trip against `tests/mock_jira.py` for both
Jira Cloud (v3) and Server (v2), including ship to a bare remote with the fake `gh`.
