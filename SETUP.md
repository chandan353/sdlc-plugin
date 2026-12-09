# Setup

This repo holds two Claude Code plugins in one marketplace (`appzlogic`):

| Part | Where | What it is |
| --- | --- | --- |
| SDLC plugin | repo root (`core/`, `skills/`, `hooks/`, `agents/`, `commands/`) | Workflow menu (`/sdlc`), requirements, hooks, autopilot, dashboard, pre-start pack |
| Project manager plugin | `pm/` | Team roster, progress, daily updates, Jira assignment, weekly email. Separate plugin on purpose |

Needs: Python 3.10+ (standard library only), git, and Claude Code (or Codex, Antigravity or Cursor: see section 2). `gh` and a Jira token are optional.

## 1. Get the repo

```bash
mkdir -p ~/projects/appzlogic && cd ~/projects/appzlogic
git clone https://github.com/chandan353/sdlc-plugin.git sdlc-plugin
cd sdlc-plugin
python3 -m unittest discover -s tests      # about 2 minutes; all should pass
```

## 2. Install the plugins in Claude Code

Straight from GitHub (no clone needed):

```text
/plugin marketplace add chandan353/sdlc-plugin
/plugin install sdlc@appzlogic
```

Or from your clone:

```text
/plugin marketplace add ~/projects/appzlogic/sdlc-plugin
/plugin install sdlc@appzlogic
/plugin install pm@appzlogic        # optional
```

To try without installing: `claude --plugin-dir ~/projects/appzlogic/sdlc-plugin`.

Optional, for the `sdlc` command outside Claude Code:

```bash
ln -s ~/projects/appzlogic/sdlc-plugin/bin/sdlc ~/.local/bin/sdlc
```

Updating later: `git pull`, then `/plugin marketplace update appzlogic` in Claude Code.

### Codex, Antigravity or Cursor instead

```bash
python3 core/sdlc.py skills install         # SDLC skills for all three tools, plus an `sdlc` launcher
python3 pm/core/pm_cli.py skills install    # project manager skills (optional, separate)
```

Then ask for `sdlc` in the tool (`$sdlc` in Codex, `/sdlc` in Cursor and Antigravity). Details, team installs and
what differs from Claude Code: [docs/other-tools.md](docs/other-tools.md).

## 3. Set up a project

In the project repo, start Claude Code and type `/sdlc`:

- **Setup** for a new project (interview), **Onboard** for existing code (Claude reads it first).
- Several repos as one product: open Claude Code in the parent folder; `/sdlc` offers workspace mode.
- A repo that used the old `install.sh` kit: run `sdlc migrate` there first.
- Jira: put `JIRA_BASE_URL`, `JIRA_EMAIL` and `JIRA_API_TOKEN` in your shell environment (never in the repo).

Full guide: [docs/user-guide.md](docs/user-guide.md). Design: [docs/design.md](docs/design.md).

## 4. Pre-start pack (optional)

Run this once per project with Claude, so small local models can work on it later without reading it whole.

```text
/sdlc  →  More workflows  →  Prepare
```

The workflow scans the repo, builds the search index, then writes file cards, module summaries, the API contract,
data model, recipes and a self-test into `.sdlc/pack/`, and commits on `chore/pre-start-pack`. The index itself
(`.sdlc/pack/index/`) is git-ignored and rebuilt on each machine.

Commands you can run by hand:

```bash
sdlc prepare scan --write-ignore          # list loose scripts to keep out of the index
sdlc prepare index                        # build (incremental after the first run)
sdlc prepare search "where is the invoice email sent"
sdlc prepare context "add GSTIN to the invoice email" --budget 8000
sdlc prepare context "fix gstin" --files src/utils/mailer.js   # quick mode, max 3 files
sdlc prepare cards --stale                # cards whose source changed
sdlc prepare selftest
sdlc prepare status --check all
```

### Embeddings

| `--embed` value | Needs | Notes |
| --- | --- | --- |
| `hash` (default) | nothing | Fast, offline, works with no model; good enough with keyword and symbol search |
| `ollama:MODEL` | Ollama running (`OLLAMA_HOST`, default `http://localhost:11434`) | e.g. `ollama pull nomic-embed-text`, then `--embed ollama:nomic-embed-text` |
| `openai:URL#MODEL` | any `/v1/embeddings` server, e.g. llama-server | e.g. `--embed openai:http://localhost:8081#bge-small` |

Changing the embedder rebuilds the index. Text is redacted (keys, tokens, PEM blocks) before it is embedded.

## Layout

```text
.claude-plugin/     plugin.json, marketplace.json (sdlc + pm)
core/               sdlc.py CLI, workflow engine, workflows/*.json, pack.py (pre-start pack)
skills/ agents/ commands/ hooks/   Claude Code parts of the SDLC plugin
pm/                 project manager plugin (its own core copy: python3 tools/sync_pm_core.py after core changes)
tests/              unittest suite; tests/mock_jira.py stands in for Jira
docs/               user guide, design, test run, local assistant plan
legacy/             old install.sh kit, kept for sdlc migrate
```
