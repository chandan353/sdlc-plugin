---
name: env-manager
description: Manage .env files and environment profiles without exposing secrets. Use when adding or changing a config key, checking for missing or invalid env variables, comparing environments (dev/staging/prod/test), switching the active profile, or when a hook blocked access to a .env file.
---

# Env manager

Direct reads and edits of `.env*` are blocked by hooks, except `.env.example`, `.sample`,
`.template` and the schema. Always go through the tool, which never prints values:

| Need | Command |
|---|---|
| See which keys each env file has (values masked) | `sdlc env list` |
| Key-by-file matrix | `... env diff` |
| Validate against `.env.example` and `.sdlc/env.schema.json` | `... env check` (exit 1 on problems) |
| Document keys missing from `.env.example` | `... env sync-example` |
| Set a non-secret value | `... env set LOG_LEVEL --file .env.staging --value debug` |
| Switch the active profile | `... env use staging` (copies `.env.staging` to `.env`, backs up to `.env.bak`) |

## Rules
- **Secrets** (passwords, tokens, keys): never put them in a command yourself. Ask the user to
  run this in their own terminal, where the value is read from stdin:
  `sdlc env set STRIPE_KEY --file .env.staging`
- When code starts using a new variable:
  1. add it to `.env.example` with an empty value or a safe default, plus a comment;
  2. add a rule to `.sdlc/env.schema.json`, for example
     `"PAYMENTS_URL": {"required": true, "pattern": "^https://", "profiles": ["staging", "production"]}`;
  3. run `env check` and report which environments still need a value.
- `profiles` refers to the file suffix: `.env` is `default`, `.env.staging` is `staging`. Use `*` for all.
- Read config in code from the environment, with a clear error when a required key is
  missing. Never fall back silently to a production value.
