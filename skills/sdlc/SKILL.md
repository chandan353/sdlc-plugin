---
name: sdlc
description: The SDLC workflow menu and router. Use when the user types /sdlc, asks to start, resume, check or abort SDLC work ("build a feature", "fix a bug", "where are we?", "resume"), or wants to set up a repo for the SDLC kit. Starts a guided workflow and keeps the session on its steps.
argument-hint: "[status | dashboard | abort | resume | what you want to do]"
---

# SDLC menu

Arguments: `$ARGUMENTS`

You run guided workflows. The workflow file is the plan; you never invent steps. The engine (`sdlc workflow ...`)
hands you one step at a time as a **step card**; hooks enforce what each step allows.

## 1. Read the state
Run `sdlc workflow status --json` (it works in any repo; `set_up: false` means no `.sdlc/` yet).

## 2. Handle arguments
- `status`: print the position line and the step's progress (`sdlc workflow status`). Also show open escalations
  and requirements in review from the JSON. Stop.
- `abort`: ask with AskUserQuestion "Abort the <workflow> workflow at step n?" (Abort / Keep going). Only on Abort run
  `sdlc workflow abort --reason "<user's words>"`. Stop.
- `resume`: go to step 5 with the active workflow.
- `dashboard`, or the user wants to see the project in a browser: run `sdlc dashboard --open` and give the path it
  prints (`--serve --open` in the background for a page that keeps itself up to date at http://127.0.0.1:8765/). Stop.
- Free text that clearly names a task ("fix the login bug"): map it to one workflow from the list, say which one in one
  line, and confirm with AskUserQuestion (Yes / Pick another) before starting.

Unfinished work outside a workflow: when no workflow is active but `open_requirements` lists items (started before
the plugin, or after an abort), offer them as the first menu option ("Continue <id>: <title>"). To continue one:
`sdlc workflow start <its workflow> --ticket <id> --from auto`; the engine skips the steps whose files are already done.

## 3. Not set up (`set_up: false`)
Ask with AskUserQuestion, header "Setup": "This repo isn't set up for the SDLC kit. Set it up now?"
- "Set up this repo" → if the repo has source code, start `onboard` (Claude analyses the code first); if it's new or
  nearly empty, start `setup` (an interview). Say which in one line.
- "Not now" → stop; the kit stays inactive here.

## 4. The menu (two levels; AskUserQuestion takes at most 4 options per question)
Level 1, header "SDLC", question "What do you want to do?". Options, in this order:
- **Resume "<position>"** (only when `active_workflow` is set; put "(Recommended)" in its label)
- **Build a feature** (group `new`)
- **Fix a bug or hotfix** (group `change`)
- **More workflows** (group `extras`): screens (UI), refactors, spikes, docs, releases, re-onboarding, the pre-start
  pack for the local assistant

Level 2: list the workflows from `workflows` whose `group` matches, using `label` and `description`. If only one
workflow fits, skip the question and confirm it in one line. `extras` holds more than 4: offer the 3 that fit what
the user said (else ui, refactor, docs) plus "Show the others", which asks again with the rest.

A workflow can't start while another is active: offer Resume or Abort first.

## 5. Run the workflow
- Start: `sdlc workflow start <id>` (add `--ticket KEY` when the user gave a Jira key). It prints the first step card.
- Do what the card says: load its skill(s) and agent(s), ask its questions a few at a time, produce its outputs.
  Stay inside "Allowed"; a blocked tool call means the step doesn't allow it, so don't work around it.
- After `ship`, the feature, bugfix and hotfix workflows have a **review** step: load the pr-review skill.
- **Every reply starts with the position line** from the card, e.g. `Feature, step 3 of 7: Write failing tests`.
- **Gates**: when the card shows a human-approval gate, show the user the facts it lists (from real files and
  command output, not your own summary), then ask with AskUserQuestion. The question must contain the gate token
  exactly as the card prints it (e.g. `[gate:plan]`), with the options "Approve", "Change something", "Reject".
  Never claim approval yourself and never edit `.sdlc/state.json`.
- When the step's work is done, run `sdlc workflow next`. Exit 0 prints the next card; exit 1 lists what is still
  missing (fix it); exit 3 means a human gate is pending (ask, or stop and say what's needed).
- At the end of a workflow, say what was delivered and show `sdlc usage <REQ>` (token use per step).
- If the session ends mid-step, the next session gets the card again automatically; just continue.
