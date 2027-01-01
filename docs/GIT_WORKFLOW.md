# Git workflow

## Branches

- **`main`** integrates reviewed app 4.1 changes. A push triggers the sync workflow for Render and Netlify.
- **`domain-deployment`**: deploy branch, updated only by the sync workflow. Do not commit to it directly.
- Short-lived work branches (`feature/<topic>`, `fix/<topic>`): branch from `main`, open a pull request into `main`,
  merge, then archive the branch (below).

## App 4.1 milestones

Keep subsequent changes on the existing integration path. Add a short entry under 4.1 in the
[changelog](../CHANGELOG.md) and link experiment IDs in the [research plan](research/app-4.1.md).
Use annotated tags `app-v4.1.0-dev.1`, `app-v4.1.0-dev.2` and so on for tested milestones.
Ordinary commits and automated data updates do not require a tag. Keep tags immutable.
Reserve `app-v4.1.0` for the finished app release. Model tags such as `v4.0` retain their original meaning.

After sync, compare `revision` from [API health](https://firescope-api.onrender.com/health) with the
deployed commit on `domain-deployment`. Confirm the milestone commit is its ancestor. Check the
[grid status](https://firescope-api.onrender.com/api/research/admin/v35-status) separately for the
serving model, tile count and build time. A missing revision leaves deployment unverified.

## Before merging

- Backend: `cd backend && python -m pytest` (or the tests for the area you touched).
- Frontend: `cd frontend && npm run build`.

## Archiving a finished branch (history is never deleted)

A branch is only a name pointing at its latest commit. Before a branch name is removed, it is tagged, so every
commit stays reachable:

```bash
git tag archive/<branch> <branch>            # local branch
git tag archive/github/<branch> origin/<branch>   # branch on GitHub
git push origin refs/tags/archive/github/<branch>
git push origin --delete <branch>
```

List archived branches with `git tag -l "archive/*"`. Bring one back with `git switch -c <branch> archive/<branch>`.
Branches archived so far: the merged GitHub branches (2026-12-10) are under `archive/github/`.

## Stashed work

If you stashed uncommitted work while switching branches (`git stash list`), restore it on the branch it belongs to:

```bash
git switch <branch>
git stash pop   # or: git stash apply stash@{n}
```
