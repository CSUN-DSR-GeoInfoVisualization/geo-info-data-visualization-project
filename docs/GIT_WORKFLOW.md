# Git workflow

## Branches

- **`main`**: the integration branch; keep it deployable. Pushing to `main` deploys: the frontend from `main`
  (Netlify), and the sync workflow merges `main` into **`domain-deployment`**, which the API deploys from.
- **`domain-deployment`**: deploy branch, updated only by the sync workflow. Do not commit to it directly.
- Short-lived work branches (`feature/<topic>`, `fix/<topic>`): branch from `main`, open a pull request into `main`,
  merge, then archive the branch (below).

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
