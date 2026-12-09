# Using the skills in Codex, Antigravity, Cursor and Gemini CLI

The SDLC skills and the project manager skills also run in other AI coding tools. Codex, Antigravity and Cursor all
read the open Agent Skills format: a folder per skill with a `SKILL.md` (a `name`, a `description`, then
instructions). The `sdlc skills` and `pm skills` commands turn this repo's Claude Code skills into that format and put
them where each tool looks. The Claude Code plugin is unchanged and keeps working.

The SDLC skills and the project manager skills are installed separately, as with the plugins.

## What you need

- A clone of this repo (see [SETUP.md](../SETUP.md)), Python 3.10+ and git.
- The tool: Codex (CLI, IDE extension or app), Antigravity, or Cursor.

## Install for yourself (every project)

```bash
cd ~/projects/appzlogic/sdlc-plugin
python3 core/sdlc.py skills install           # SDLC skills, for all three tools
python3 pm/core/pm_cli.py skills install      # project manager skills (optional, separate)
```

This writes the skills, then puts small `sdlc` and `pm` launchers in `~/.local/bin` so the tool's shell can run them
(add `~/.local/bin` to your PATH if it isn't). Start a new session in the tool afterwards.

| Tool | Where the skills go (user scope) | How you call one |
|---|---|---|
| Codex | `~/.agents/skills/` | `$sdlc`, or pick it from `/skills`; Codex also picks a skill by its description |
| Cursor | `~/.agents/skills/` | `/sdlc` in Agent chat, or automatically |
| Antigravity (app and its CLI, `agy`) | `~/.gemini/config/skills/` | `/sdlc`, or automatically; in `agy`, `/skills reload` after installing |
| Gemini CLI | `~/.agents/skills/` | `/skills list` shows them; ask for the SDLC menu and it asks you to allow the `sdlc` skill once |

One tool only: `--tool codex` (or `antigravity`, `cursor`, `gemini`; repeat or comma-separate). Your own launcher already at
`~/.local/bin/sdlc` is never overwritten; `--no-bin` skips the launchers.

## Install for a whole team (one project)

```bash
cd your-project
python3 ~/projects/appzlogic/sdlc-plugin/core/sdlc.py skills install --scope project
git add .agents/skills && git commit -m "chore: SDLC skills for Codex, Antigravity and Cursor"
```

Codex, Antigravity, Cursor and Gemini CLI all read `.agents/skills/` in the repo, so everyone who opens the project gets the skills. These copies
name no local path; each person still needs the `sdlc` command (a clone of this repo plus
`python3 core/sdlc.py skills install`, or a link: `ln -s ~/projects/appzlogic/sdlc-plugin/bin/sdlc ~/.local/bin/sdlc`).

## Then, in each project

Claude Code enforces the rules with its hooks while it works. The other tools have no such hooks here, so turn on the
checks every tool passes through (see "Any AI tool" in the [user guide](user-guide.md#any-ai-tool)):

```bash
sdlc rules           # the team rules in AGENTS.md (Codex, Cursor and Antigravity read it)
sdlc rules --file GEMINI.md   # Gemini CLI reads GEMINI.md by default
sdlc hooks install   # git hooks: no secrets, no protected branches, stay in the requirement's scope
sdlc ci install      # PR check in GitHub Actions
```

## Using it

Ask for `sdlc` (`$sdlc` in Codex, `/sdlc` in Cursor and Antigravity) and it offers the same menu as in Claude Code:
set up, feature, bugfix and the rest. What is different from Claude Code:

| In Claude Code | In Codex, Antigravity and Cursor |
|---|---|
| Hooks show the step card every turn | The skill tells the agent to run `sdlc workflow card` at the start of each reply |
| Hooks block edits the step doesn't allow | The agent keeps to the card's "Allowed" line; the git hooks and PR check reject commits and PRs outside scope, on protected branches or with secrets |
| Approvals are answered in Claude's question box | **You approve in your own terminal:** `sdlc workflow approve` (or `sdlc workflow approve plan --reject --reason "..."`). It shows the gate and asks you to type `approve`. It only works at a real terminal, and the skills tell the agent never to run it |
| Questions use Claude's option picker | The agent asks in plain text with numbered options |
| Agents (analyst, verifier) run as subagents | `sdlc-requirement-analyst` and `sdlc-requirement-verifier` are skills, run as a subagent where the tool has them, otherwise as a separate pass |
| `/sdlc:pick AS-123`, `/sdlc:dashboard` | the `sdlc-pick` and `sdlc-dashboard` skills |
| Token use per step (`sdlc usage`) | not recorded (it reads Claude Code transcripts) |

Commits made with another tool should carry a trailer naming it (`Agent: codex`, `Agent: antigravity`,
`Agent: cursor`), so the PR check and reports can compare tools. Set `SDLC_AGENT=codex` (or the tool's name) in the
tool's environment if you want change events tagged too.

The project manager skills work the same way: ask for `pm-manager`. It confirms in plain text before it creates or
assigns tickets, changes the roster or sends email.

## Names

Skills are installed with a prefix so they can't clash with other skills in a shared folder: the menu is `sdlc`, the
step skills are `sdlc-<name>` (a step card's `verification` is `sdlc-verification`), and the project manager skills
are `pm-manager`, `pm-team`, `pm-guidance`, `pm-planning`, `pm-reporting` and `pm-daily`.

## Updating and removing

After `git pull`, run the same install command again: it replaces the skills it wrote earlier and leaves any other
skill alone. `sdlc skills status` shows what is installed where; `sdlc skills uninstall` removes only these skills
(`pm skills uninstall` for the project manager's). `sdlc skills export DIR` writes them to any folder, for a tool
not listed here.

The installed copies are generated: change the skills in this repo (`skills/`, `agents/`, `commands/`,
`pm/skills/`) and install again, rather than editing the copies.
