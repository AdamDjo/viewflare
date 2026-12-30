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
   **Every ticket starts from `develop`. No stacked branches** (a branch made from another
   ticket's branch): tickets are independent and can be merged in any order.
3. Commit with [Conventional Commits](https://www.conventionalcommits.org): `feat(scope): add something`, `fix(scope): ...`, `chore`, `docs`, `refactor`, `test`.
4. Open a PR to `develop`. Title: `#12 · Short summary`. Body: fill in the template and keep `Closes #12`.
5. CI must be green. PRs are squash-merged and the branch is deleted.

## Database migrations

Each migration is its own file in `backend/viewflare/migrations/`, so two tickets never edit the
same lines.

1. Create `backend/viewflare/migrations/<YYYYMMDD>_<HHMM>_<short_name>.py`, using the current
   date and time, e.g. `20261206_1430_add_playlists.py`. Names are unique and sort by time.
2. In it, put a docstring that says why, and an `SQL` string with the SQL to run.
3. That is all: there is no list to update. At start, ViewFlare applies the files it has not
   run yet (recorded by name in `schema_migrations`), in name order, each in a transaction.

Never edit a migration that has shipped: add a new one. The `0001_` to `0014_` files are the old
numbered migrations; do not add files with that style of name.

### Working on several branches with one dev database

A migration applied on one branch is unknown on the others, and ViewFlare refuses to start on a
database with unknown migrations. On your dev machine, set `VIEWFLARE_DEV_MODE=1` in `.env`: the
unknown migrations are then logged as a warning, the app starts and applies its own missing
migrations. A migration already recorded is never run twice. Never set it on a real install.

## Shared lists

Keep additions to shared lists from colliding with other tickets. In `core/features.py`, add a new
feature next to the entry it relates to, not at the end of `REGISTRY`.

## Releases

Push a `release/X.Y.Z` branch from `develop`. GitHub Actions creates the tag, the GitHub release with generated notes, and the PR to `main`. After the merge, bring `main` back into `develop`.

## Security

Never commit secrets (`.env`, tokens, passwords). Report vulnerabilities privately, see [SECURITY.md](SECURITY.md).
