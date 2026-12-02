---
name: project-pack
description: Write the pre-start pack (file cards, module summaries, API contract, data model, recipes, self-test) that lets small local models work on a project without reading it whole. Use in the prepare workflow, or when asked to make a codebase ready for a local coding assistant.
disable-model-invocation: true
---

# Pre-start pack

The readers are small local models (7B to 16B) with a 4K to 8K token working budget. They can't read the project,
so the pack is all they know about it. Every line must be true, short, and say where in the code it comes from.
Write from the code, never from old docs: old docs go in the mismatch list instead.

## Size limits (hard)
| File | Limit |
| --- | --- |
| .sdlc/project.md | 600 tokens (about 450 words) |
| .sdlc/glossary.md | 400 tokens; one line per word: `- **Issue**: one magazine issue (not a bug)` |
| .sdlc/architecture.md | 800 tokens |
| .sdlc/conventions.md, .sdlc/testing.md, .sdlc/data-model.md | 500 to 600 tokens each |
| .sdlc/pack/modules/<folder>.md | 300 tokens |
| .sdlc/pack/files/<path>.md (a card) | 300 tokens; a big file may use 500 |
| .sdlc/pack/recipes/<job>.md | 400 tokens |

## File cards
`sdlc prepare card PATH --write` writes the skeleton: front matter (file, source hash, risk), the functions with
line ranges, what it imports, what uses it, its tests. Your job is the words:
- **Purpose**: one or two lines: what the file is for, and where its real logic is if that's surprising
  ("route handlers hold the order logic; there is no order service").
- **Each function**: one line, verb first, with the side effects that matter: "Creates the Razorpay order and
  saves a PENDING Order row." Not "handles orders".
- **Notes**: what a newcomer would get wrong (a global, an order dependency, a mocked call in tests), or "none".
- Leave the front matter, line ranges and lists as generated. If they look wrong, the code changed: re-run
  `sdlc prepare card PATH --write`, which keeps your descriptions by function name.
- Never copy secret values, tokens, keys or customer data into a card. Name env variables only.

## Module summaries (.sdlc/pack/modules/<folder>.md)
`# <folder>`, then: what lives here (2 lines), entry points (file:function), how it connects to other folders,
and the 3 to 5 files a change usually touches. The repo root is `root.md`; nested folders use their path with
`/` (e.g. `modules/src/routes.md`).

## API contract (.sdlc/pack/contracts/api.md)
One table row per endpoint: `| METHOD | path | handler file:line | models | auth | called from |`. "called from" lists
the web, admin and mobile files that call it (search for the path). In a workspace this file is the map between
repos, so it is written at the workspace root.

## Recipes (.sdlc/pack/recipes/<job>.md)
`# <Job>`, then numbered steps. Each step names an exact file, the existing example to copy (file:line), and the
check that proves it worked. End with the test to add and the command to run. Base them on how past changes
were really made (`git log --stat`, requirements). 4 to 6 recipes; the jobs that come up most often.

## Mismatch list (.sdlc/pack/mismatches.md)
`| doc | says | code shows | evidence |`. Example: `| ARCHITECTURE.md | TypeScript backend | JavaScript (no
tsconfig, src/*.js) | package.json, src/index.js |`. The user decides per row: fix now or flag only.

## Self-test (.sdlc/pack/selftest.md)
10 lines: `- <question a developer would ask> -> <file>, <file>`, using the paths `sdlc prepare search` prints.
Mix plain-language questions ("where is the invoice email sent?") with name lookups. When a question misses,
improve the card or summary that should have matched it; don't reword the question to pass.

## Order of work
Facts from code first (contract, data model, test commands), then cards module by module, then summaries and
project docs from the cards, then recipes, then the self-test. Re-index (`sdlc prepare index`) after writing
cards so the search can use them.
