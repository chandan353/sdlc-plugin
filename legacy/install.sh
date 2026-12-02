#!/usr/bin/env bash
# Legacy fallback for machines without plugin support: copies the kit into a repo's .claude/ (v1 behaviour).
#   legacy/install.sh /path/to/project
# Prefer the plugin (see README). Don't use both in one repo, or every guard runs twice.
set -euo pipefail
KIT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="$(cd "${1:?usage: legacy/install.sh /path/to/project}" && pwd)"

mkdir -p "$TARGET/.claude/sdlc" "$TARGET/.claude/steering" "$TARGET/.claude/agents" "$TARGET/.claude/commands"
cp "$KIT/core/sdlc.py" "$KIT/core/workflow.py" "$KIT/core/usage.py" "$TARGET/.claude/sdlc/"
mkdir -p "$TARGET/.claude/sdlc/workflows" && cp "$KIT"/core/workflows/*.json "$TARGET/.claude/sdlc/workflows/"
mkdir -p "$TARGET/.claude/sdlc/templates" && cp -r "$KIT"/core/templates/. "$TARGET/.claude/sdlc/templates/"
cp "$KIT/bin/sdlc-autopilot" "$TARGET/.claude/sdlc/autopilot.sh"
sed -i.bak 's#Bash(sdlc:\*)#Bash(python3 .claude/sdlc/sdlc.py:*)#; s#"/sdlc:pick #"/pick #' "$TARGET/.claude/sdlc/autopilot.sh" \
  && rm -f "$TARGET/.claude/sdlc/autopilot.sh.bak"
{ cat "$KIT/core/steering.md"; printf '\n## Tool\nIn this repo `sdlc` means `python3 .claude/sdlc/sdlc.py`.\n'; } > "$TARGET/.claude/steering/sdlc.md"
for s in "$KIT"/skills/*/; do
  n="$(basename "$s")"; mkdir -p "$TARGET/.claude/skills/$n"; cp -r "$s." "$TARGET/.claude/skills/$n/"
done
cp "$KIT"/agents/*.md "$TARGET/.claude/agents/"
cp "$KIT"/commands/*.md "$TARGET/.claude/commands/"

# Merge hooks into existing settings.json (keeps the user's own settings and hooks).
python3 - "$KIT/legacy/settings.json" "$TARGET/.claude/settings.json" <<'PY'
import json, os, sys
kit = json.load(open(sys.argv[1]))
dst = json.load(open(sys.argv[2])) if os.path.exists(sys.argv[2]) else {}
hooks = dst.setdefault("hooks", {})
for event, groups in kit["hooks"].items():
    existing = hooks.setdefault(event, [])
    for g in groups:
        if g not in existing:
            existing.append(g)
json.dump(dst, open(sys.argv[2], "w"), indent=2)
PY

# Import the steering file from CLAUDE.md.
touch "$TARGET/CLAUDE.md"
grep -q "@.claude/steering/sdlc.md" "$TARGET/CLAUDE.md" || cat "$KIT/legacy/CLAUDE.md.snippet" >> "$TARGET/CLAUDE.md"

(cd "$TARGET" && CLAUDE_PROJECT_DIR="$TARGET" python3 .claude/sdlc/sdlc.py init)
echo "Installed (legacy copy). Restart Claude Code in $TARGET to load the hooks, skills and agents."
