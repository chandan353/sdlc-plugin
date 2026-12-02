---
name: project-standards
description: Set up a repository's engineering standards: primary branch, branching model, commit convention, PR template, CI, Jira link and autopilot risk tiers. Use when onboarding a new project, when asked "set up this project", "/setup-project", or to change branching or PR standards.
---

# Project setup

Goal: one short conversation, then `sdlc setup` writes the standards. Ask only what you can't detect.

1. **Detect.** Check the default branch (`git symbolic-ref refs/remotes/origin/HEAD`), the existing branches
   (`git branch -r`), `package.json` scripts, any existing `.github/` templates and workflows, and the stack.
2. **Propose this template to the user** and ask them to confirm or change it:

   | Standard | Default |
   |---|---|
   | Primary (production) branch | the detected default, usually `main` |
   | Integration branch | none (GitHub flow). Offer `develop` only if they run a separate staging line |
   | Work branches | `feature/ fix/ hotfix/ chore/ refactor/ docs/` + `<TICKET>-<slug>`, from the base branch |
   | Long-running variants | `campaign/<name>`: only campaign-specific changes; generic fixes go to the primary branch first, then get merged into the campaign |
   | Commits | `type(scope): TICKET summary` (Conventional Commits) |
   | PR | title `TICKET: summary`, the template, CI green, 1 approval, squash merge |
   | Checks | detected test, lint and build commands |
   | Jira | site URL, project key, and Cloud vs Server |
   | Autopilot gates | plan approval for high-risk paths (payments, auth, invoices, schema, emails, dependencies) |

3. **Write.** Run `sdlc setup --primary <b> [--integration develop] --test-cmd "..." --build-cmd "..." --lint-cmd "..." --jira-url <url> --jira-project <KEY>`.
   It writes `.sdlc/config.json`, `.github/pull_request_template.md`, `.github/workflows/ci.yml`,
   `docs/WORKFLOW.md` and `.github/branch-protection.json`. It never overwrites existing templates without `--force`.
4. **Tune the risk tiers.** Edit `autopilot.risk_high` and `risk_medium` in `.sdlc/config.json` to match this
   codebase's real payment, auth, schema and email paths. Show the user the result.
5. **Hand over the human-only steps:**
   - Set `JIRA_EMAIL` and `JIRA_API_TOKEN` in their shell profile (never in the repo), then run `sdlc jira check`.
   - Turn on branch protection: `gh api -X PUT repos/<owner>/<repo>/branches/<primary>/protection --input .github/branch-protection.json` (needs admin).
   - Create the Jira labels `ai-ready` and `ai-plan-approved`, plus a `Blocked` status if the workflow lacks one.
   - Commit the setup on a `chore/` branch and open a PR.
