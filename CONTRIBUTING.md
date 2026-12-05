# Contributing to viewflare

Thanks for helping! Every change follows the same path: **issue → branch → pull request**.

## Branches

- `main`: released versions only.
- `develop`: work in progress, the default branch. Branch from it, open PRs against it.
- Nobody pushes directly to `main` or `develop`.

```
feature/<issue>-<short-name>   # new feature        → PR to develop
fix/<issue>-<short-name>       # bug fix            → PR to develop
chore/<issue>-<short-name>     # tooling, docs      → PR to develop
hotfix/<issue>-<short-name>    # urgent fix         → PR to main, then sync develop
release/<X.Y.Z>                # release candidate  → PR to main (opened automatically)
```

## Workflow

1. Open an issue (or pick an existing one).
2. Create a branch from `develop` named after the issue, e.g. `feature/12-settings-page`.
3. Commit with [Conventional Commits](https://www.conventionalcommits.org): `feat(scope): add something`, `fix(scope): ...`, `chore`, `docs`, `refactor`, `test`.
4. Open a PR to `develop`. Title: `#12 · Short summary`. Body: fill in the template and keep `Closes #12`.
5. CI must be green. PRs are squash-merged and the branch is deleted.

## Releases

Push a `release/X.Y.Z` branch from `develop`. GitHub Actions creates the tag, the GitHub release with generated notes, and the PR to `main`. After the merge, bring `main` back into `develop`.

## Security

Never commit secrets (`.env`, tokens, passwords). Report vulnerabilities privately, see [SECURITY.md](SECURITY.md).
