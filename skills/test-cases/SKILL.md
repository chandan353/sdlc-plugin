---
name: test-cases
description: Write the test cases for a requirement before any test code - a plain-language table in .sdlc/testcases/<REQ>.md covering every acceptance criterion with positive, negative and edge cases. Use in the "Write test cases" step of the feature, bugfix, hotfix and UI workflows, or when asked to write or review test cases.
---

# Test cases

Test cases come before test code. They say, in words a reviewer or QA person can follow, what will be tried and what
must happen. The automated tests in the next step are written from them.

## Write them
1. `sdlc testcases new <REQ>` creates `.sdlc/testcases/<REQ>.md` with one row per acceptance criterion and one
   negative row to fill in.
2. Fill each row:
   - **Criterion**: the AC it proves (`AC1`). A case can name more than one.
   - **Type**: `positive` (the happy path), `negative` (bad input, missing permission, a failing dependency),
     `edge` (empty, maximum, boundary values, time zones, concurrency) or `regression` (the bug's reproduction).
   - **Steps**: short and concrete, with the data used ("log in as a user with no orders").
   - **Expected result**: what must be true afterwards, observable from outside ("the total shows 0.00").
   - **Automated test**: the scenario id it maps to (`S1`), a test name, or `manual` with a reason.
3. Add the cases a careful tester would try beyond the happy path: at least one negative or edge case per criterion
   where it makes sense. For a bug, the reproduction is a `regression` case.
4. `sdlc testcases check <REQ>` must pass: every criterion covered, no empty steps or expected results, at least
   one negative, edge or regression case.

## Keep them honest
- A case you can't state an expected result for means the criterion isn't testable yet: fix the criterion first.
- Don't write a case for behaviour outside the requirement's scope; note it under `## Decisions` instead.
- If the build shows a case was wrong, update the table and say why in the commit. The table goes into the PR
  description (`sdlc ship`), and the CI PR check reads it there.
