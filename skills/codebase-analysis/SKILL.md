---
name: codebase-analysis
description: Analyse an existing codebase (stack, layout, entry points, tests, CI, conventions, risky areas) and write the findings into the .sdlc architecture, conventions and testing docs with file references. Use in the onboard workflow or when asked to document how an existing repo works.
---

# Codebase analysis

Goal: docs that describe the code as it is, each claim backed by a file path, plus a short list of questions only
a person can answer.

## 1. Read, cheapest first
1. Manifests and tooling: `package.json`, `pyproject.toml`/`requirements*.txt`, `go.mod`, `pom.xml`, `Dockerfile`,
   `docker-compose*.yml`, lint/format configs (`.eslintrc*`, `.prettierrc*`, `ruff.toml`, `.editorconfig`).
2. Layout: `git ls-files | head -300` and the top two folder levels. Find entry points (server start, routes, CLI, jobs).
3. Tests: test folders, framework config, how they run (`scripts.test`, `Makefile`), rough count.
4. CI and delivery: `.github/workflows/`, other CI files, deploy scripts, environments named in config.
5. History: `git log --oneline -30` and `git shortlog -sn | head` for commit style and active areas.
6. Integrations: SDK imports for payments, email, auth, storage, queues. Names only; never open `.env` files
   (use `sdlc env list` for key names).

In a workspace, do this per repo (`sdlc workspace list`), then work out how the repos connect (API base URLs,
shared types, events).

## 2. Write
- `.sdlc/architecture.md`: Overview (components and how a request flows, with paths), Environments, Integrations,
  and Risky areas (payments, auth, schema/migrations, emails, anything without tests).
- `.sdlc/conventions.md`: Style (formatter, linter, naming as seen in the code) and Patterns (error handling, data
  access, folder rules), each with an example path.
- `.sdlc/testing.md`: Frameworks and commands (the exact commands that work), What to test, Test data.
- Suggest a `docs_map` for `.sdlc/config.json`: which globs, when changed, mean which doc must be re-verified, e.g.
  `{"architecture.md": ["src/routes/**", "migrations/**"], "testing.md": ["jest.config.*", ".github/workflows/**"]}`.

Mark anything uncertain as `TODO: ask: <question>` so it shows up in `sdlc docs check`, and collect those
questions for the interview step. Run `sdlc docs touch <doc>` after writing each doc.
