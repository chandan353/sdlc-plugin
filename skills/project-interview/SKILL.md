---
name: project-interview
description: Interview the user about a project in small batches and write the answers into CLAUDE.md and the .sdlc project docs (project, architecture, conventions, testing, glossary, decisions). Use in the setup and onboard workflows, or when asked to document a project's goals, users, stack or conventions.
---

# Project interview

The docs you write are what every later session reads first, so they must be true, short and specific.

## How to ask
- Ask **2 to 4 questions per batch**. Use AskUserQuestion when the answers fit options (stack, hosting, yes/no,
  committed vs local); ask in plain text when the answer is free-form. Never ask for something you can read from
  the repo: detect it and ask the user to confirm.
- After each batch, **write the answers into the doc straight away**, replacing that section's `TODO:` lines.
  Don't hold answers in your head across batches; a session can end at any time and the next one resumes from the docs.
- If the user doesn't know, write `Unknown, ask <person or team>` rather than a guess. Never invent facts.
- Keep each section to a few lines or a small table. Link files instead of describing them at length.

## Where answers go
| Doc | Sections |
|---|---|
| `CLAUDE.md` | first line: what the project is; the links block stays as generated |
| `.sdlc/project.md` | Goal, Users, Goals and non-goals, Repositories, Definition of done |
| `.sdlc/architecture.md` | Overview, Constraints, Environments, Risky areas, Integrations |
| `.sdlc/conventions.md` | Style, Patterns, Branches commits and PRs, Jira |
| `.sdlc/testing.md` | Frameworks and commands, What to test, Test data and environments, CI |
| `.sdlc/glossary.md` | one row per domain term |
| `.sdlc/decisions/NNNN-title.md` | one ADR per real choice (copy `0000-template.md`, number from 0001) |

In a workspace (several repos), `project.md` › Repositories lists each repo with its role, stack and owner, and
architecture describes how they talk to each other (APIs, events, shared databases).

## Keep docs current
Every doc has a `Last verified: YYYY-MM-DD` line. When you change a doc, run `sdlc docs touch <doc>`
(e.g. `sdlc docs touch architecture.md`). `sdlc docs check` lists missing docs and sections still at TODO.
