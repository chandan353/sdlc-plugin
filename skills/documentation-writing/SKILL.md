---
name: documentation-writing
description: Write or update docs that are true to the code - README, guides, API docs and the .sdlc project docs - for a named reader, with working links and a Last verified date. Use in the docs workflow, in any step that must update docs (docs_current), or when asked to document something.
---

# Documentation writing

## Who and what
Name the reader (new developer, API consumer, operator, end user) and what they must be able to do after reading.
Write only what serves that; link to the rest.

## True to the code
- Every command, path, flag, env key name and example must be checked: run the command, open the file. Never invent
  output. Never paste secret values; name the env key and say where it is set.
- Prefer short steps, tables for options, and one runnable example over long prose.
- Link relatively within the repo (`[Testing](../.sdlc/testing.md)`); the docs workflow checks that each relative link
  resolves.

## Keep it current
- Project docs (`CLAUDE.md`, `.sdlc/*.md`) carry `Last verified: YYYY-MM-DD`. After changing one, run
  `sdlc docs touch <doc>`. `sdlc docs check` lists missing docs and sections still at TODO.
- `docs_map` in `.sdlc/config.json` ties paths to docs (`"architecture.md": ["src/routes/**"]`); a change to those
  paths fails verify until the doc is updated and re-dated. Add a mapping when you notice a doc that tracks code.
- A lasting decision goes in an ADR (`.sdlc/decisions/NNNN-title.md`) rather than buried in a guide.
