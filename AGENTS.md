# FireScope: where everything lives

FireScope is an open wildfire risk map for California (and a West pilot): a Flask API with a scored risk grid
(`backend/`), a React map (`frontend/`), and the research that builds and tests the model (`docs/research/`).
This file only routes. Every folder named here explains itself in its own README.

| I want to... | Go to |
|---|---|
| Understand the whole system | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), then [README.md](README.md) |
| Work on the API, routes, alerts, database | [backend/README.md](backend/README.md); routes in `backend/routes/`, services in `backend/services/` |
| Work on the live model (v4.0) or scheduled jobs | [backend/ml/README.md](backend/ml/README.md) and the generated [backend/ml/INDEX.md](backend/ml/INDEX.md) |
| Run or read a model experiment | `backend/ml/research/` (code, run as `python -m ml.research.<name>`); results in [docs/research/lessons-and-test-registry.md](docs/research/lessons-and-test-registry.md) and `docs/research/results/` |
| Work on the map and pages | [frontend/README.md](frontend/README.md); components in `frontend/src/components/` |
| Change a scheduled job | `.github/workflows/` (one file per job) and `render.yaml` |
| Change the database schema | `migrations/` (Alembic) |
| Build static data or one-off maintenance | `scripts/` |
| Branches, releases, archived work | [docs/GIT_WORKFLOW.md](docs/GIT_WORKFLOW.md), [CHANGELOG.md](CHANGELOG.md) |
| Contribute | [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) |

## Rules that hold everywhere

- Production code never imports `backend/ml/research/`; `python scripts/ml_index.py` checks this and rebuilds the index.
- Tests: `python -m pytest backend/tests` from the repo root (it picks up `backend/pytest.ini`); `tests/` holds monitoring and frontend checks.
- Every model test is registered before it is scored, and its result goes in the research registry, win or lose.
- Secrets live only in environment variables (`.env.example` lists them); never commit a key.

<!-- gitnexus:start -->
# GitNexus — Code Intelligence

This project is indexed by GitNexus as **geo-info-data-visualization-project** (6477 symbols, 14875 relationships, 300 execution flows). Use the GitNexus MCP tools to understand code, assess impact, and navigate safely.

> Index stale? Run `node .gitnexus/run.cjs analyze` from the project root — it auto-selects an available runner. No `.gitnexus/run.cjs` yet? `npx gitnexus analyze` (npm 11 crash → `npm i -g gitnexus`; #1939).

## Always Do

- **MUST run impact analysis before editing any symbol.** Before modifying a function, class, or method, run `impact({target: "symbolName", direction: "upstream"})` and report the blast radius (direct callers, affected processes, risk level) to the user.
- **MUST run `detect_changes()` before committing** to verify your changes only affect expected symbols and execution flows. For regression review, compare against the default branch: `detect_changes({scope: "compare", base_ref: "main"})`.
- **MUST warn the user** if impact analysis returns HIGH or CRITICAL risk before proceeding with edits.
- When exploring unfamiliar code, use `query({query: "concept"})` to find execution flows instead of grepping. It returns process-grouped results ranked by relevance.
- When you need full context on a specific symbol — callers, callees, which execution flows it participates in — use `context({name: "symbolName"})`.

## Never Do

- NEVER edit a function, class, or method without first running `impact` on it.
- NEVER ignore HIGH or CRITICAL risk warnings from impact analysis.
- NEVER rename symbols with find-and-replace — use `rename` which understands the call graph.
- NEVER commit changes without running `detect_changes()` to check affected scope.

## Resources

| Resource | Use for |
|----------|---------|
| `gitnexus://repo/geo-info-data-visualization-project/context` | Codebase overview, check index freshness |
| `gitnexus://repo/geo-info-data-visualization-project/clusters` | All functional areas |
| `gitnexus://repo/geo-info-data-visualization-project/processes` | All execution flows |
| `gitnexus://repo/geo-info-data-visualization-project/process/{name}` | Step-by-step execution trace |

## CLI

| Task | Read this skill file |
|------|---------------------|
| Understand architecture / "How does X work?" | `.claude/skills/gitnexus/gitnexus-exploring/SKILL.md` |
| Blast radius / "What breaks if I change X?" | `.claude/skills/gitnexus/gitnexus-impact-analysis/SKILL.md` |
| Trace bugs / "Why is X failing?" | `.claude/skills/gitnexus/gitnexus-debugging/SKILL.md` |
| Rename / extract / split / refactor | `.claude/skills/gitnexus/gitnexus-refactoring/SKILL.md` |
| Tools, resources, schema reference | `.claude/skills/gitnexus/gitnexus-guide/SKILL.md` |
| Index, status, clean, wiki CLI commands | `.claude/skills/gitnexus/gitnexus-cli/SKILL.md` |

<!-- gitnexus:end -->
