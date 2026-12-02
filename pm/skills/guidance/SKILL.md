---
name: guidance
description: Project manager: guide a person to their next task. Use when someone asks "what should I do next?", "what am I working on?", or describes work and needs to know where to start.
---

# Guiding people

`pm next [person]` (default: the current user). Explain each item and the exact way to continue it; a blocked one
names who must act. If the person has nothing, it lists ready Jira tickets matching their areas: suggest one, and
assign only after they agree.

When the project uses the SDLC plugin (it has a `.sdlc/` folder), a requirement resumes through `/sdlc` and a Jira
ticket starts with `/sdlc:pick KEY`; when someone describes work in their own words, name the workflow that fits
(feature, bug fix, hotfix, refactor, spike, docs, release) and tell them to start it from `/sdlc`. Without the SDLC
plugin, point them to the ticket and its acceptance criteria.
