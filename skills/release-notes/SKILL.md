---
name: release-notes
description: Prepare a release - collect the requirements merged since the last tag, write reader-facing release notes, choose the semantic version and bump the version files and CHANGELOG. Use in the release workflow or when asked for release notes, a changelog or a version bump.
---

# Release notes

## Collect
`sdlc release collect [--since <tag>]` reads the commits on the base branch since the latest tag, groups them by
requirement and kind (breaking, features, fixes, other), suggests the next version and writes
`.sdlc/releases/next.json` plus draft notes in `.sdlc/releases/next.md`. Check with the user:
commits without a requirement, and anything that shouldn't ship yet.

## Write for readers
- Fill the Summary: two or three sentences on what changes for users.
- Rewrite titles as outcomes ("Order totals are correct for prices sent as text") rather than implementation.
- Breaking changes first, each with what users must do. Drop purely internal items or fold them into one line.
- Keep requirement ids in brackets so people can trace them.

## Version
Semantic versioning: breaking change → major (minor while below 1.0), any feature → minor, otherwise patch.
`sdlc release prepare X.Y.Z` makes the release requirement and branch, bumps `package.json` / `pyproject.toml` /
`VERSION`, and puts the notes at the top of `CHANGELOG.md`. If there is a `package-lock.json`, update it with
`npm install --package-lock-only` and include it.

## What stays human
Merging the release PR, creating and pushing the tag (`git tag -a vX.Y.Z -m "vX.Y.Z" && git push origin vX.Y.Z`),
publishing packages and deploying. Say so in the final report; never do them.
