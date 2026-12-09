---
name: pr-review
description: Review a pull request the SDLC workflow just opened, before a person spends time on it - run the built-in code review (and security review for medium or high risk), fix the important findings in scope, re-push, and record the result with `sdlc review record`. Use in the review step of the feature, bugfix and hotfix workflows, or when asked to review the PR you opened.
---

# PR review

The PR is open and the requirement is `in-review`. This step catches what a reviewer would catch, so the person who
reviews spends their time on design and intent, not on bugs. Merging stays with people.

## 1. Check it against the requirement first
`sdlc review context {req}` prints the acceptance criteria, the scenarios with their tests, the written test cases
and the scope. Go through the diff (`gh pr diff`, or `git diff <base>...HEAD`) with that list:
- For every **test case**: is the behaviour in the diff, and does an automated test assert its expected result? A
  test that only runs the code without checking the expected result doesn't count. `manual` cases need nothing
  automated, but say how they were checked.
- For every **acceptance criterion**: is it really met, not just ticked?
- Every gap is an **important** finding. Post a PR comment with a table "Test case | Implemented | Test asserts it"
  (yes, no or manual) so the human reviewer sees the coverage at a glance.

## 2. Run the reviews
Give each review the output of `sdlc review context {req}` so it checks against the requirement too.
- Code review: run the built-in `/code-review` on the PR with `--comment`, so findings land on the PR as inline
  comments where the human reviewer will see them. Use the default effort; don't pick `max`.
- Security review: when `sdlc risk {req}` says **medium** or **high**, also run the built-in `/security-review`.
- If neither is available in this tool, read the PR diff yourself (`git diff <base>...HEAD`) against the acceptance
  criteria, the scope and `.sdlc/conventions.md`, and list findings the same way.
- The CI job from `sdlc ci install` may review the PR too. Read its comments if they are there; don't repeat them.

## 3. Sort the findings
- **Important**: a real bug, a security problem, a criterion that isn't actually met, a test case with no
  implementation or no asserting test, broken tests, data loss.
- **Minor**: style, naming, small cleanups. Don't fix these in this step; leave them on the PR.
- A finding outside the requirement's scope is not yours to fix here: leave it on the PR for the reviewer.

## 4. Fix, at most 2 rounds
For each important finding inside scope: fix it, keep the tests green, commit (`fix(scope): {req} review: ...`),
then `sdlc ship {req}` again. It re-verifies, pushes and updates the PR. After 2 rounds, stop fixing: whatever is
still open goes to the human reviewer as a PR comment that says what it is and why it wasn't fixed.

## 5. Record it
```
sdlc review record {req} --found 5 --important 2 --fixed 2 --rounds 1 --tool code-review --tool security-review
```
- `--found` all findings, `--important` how many of those were important, `--fixed` how many you fixed and pushed.
- Important findings still open after 2 rounds: record the numbers and add `--waive "what is left and why"`.
- No review could run at all (no tool, no network): `sdlc review record {req} --waive "why"`. Say so in the PR too.
- The step finishes when every important finding is fixed, or the record carries a reason (`--waive`).

Then report to the user in a few lines: the PR link, what the review found, what you fixed, and what is left for
the human reviewer. Don't claim the PR is approved; only a person approves and merges.
