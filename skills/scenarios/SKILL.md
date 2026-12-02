---
name: scenarios
description: Write Given/When/Then scenarios for a requirement and link each one to a test. Use when defining a requirement's behaviour, covering acceptance criteria with scenarios, or checking which scenarios still lack a test.
---

# Scenarios

Scenarios are the contract between the acceptance criteria and the tests. Implementation is the test-first-implementation skill.

## 1. Write scenarios (`.sdlc/scenarios/REQ-xxx.feature`)
- One scenario per observable behaviour. Cover the happy path, validation and error paths,
  edge cases (empty, max, duplicates, concurrency), permissions, and any regression the user mentioned.
- Tag each scenario with a stable id: `@S1`, `@S2`, ... Never renumber; add new ids instead.
- Use concrete example values, not "valid data".
- Every acceptance criterion must be covered by at least one scenario. Note `# covers AC2` above it.
- Review the scenarios with the user before coding. They are the contract.

## 2. Link tests to scenarios
Reference the scenario id in the test, for example:
```python
def test_REQ_012_S1_login_with_valid_password(): ...
```
```ts
it("REQ-012:S2 rejects wrong password", ...)
```
`sdlc scenarios REQ-012` shows which scenarios still have no test (exit code 1 if any).
If the project uses a real BDD runner (pytest-bdd, behave, cucumber-js), point it at the same
`.feature` file instead of duplicating it.
