# ADR-0001: Public Repository Count + GraphQL Annual Commits for GitHub Overview

- **Status:** Accepted
- **Date:** 2026-12-28
- **Deciders:** Jose Myrson O. Beros (repository owner)
- **Supersedes (for `/api/github/overview`):**
  - `specs/feature/2026-12-25-github-telemetry-closeout/` — **retired and deleted** (was committed in `ab4d58b` as "implementation pending").
  - Overview telemetry rules of `specs/feature/2026-11-06-live-github-telemetry-showcase/` (`OverviewState`, `BackgroundTasks` commit scans, `49` fallback) and commit `03c1589` (historical record only; banners added to that folder).
  - Legacy overview cache keys `commits_total_{username}` and `commits_total_pending_*`.

## Context

Two conflicting specification suites existed simultaneously on `TelemetryBranch`:

1. `specs/feature/2026-11-25-about-two-panel-github-telemetry/` (ground truth aligned with `specs/constitution.md` 2026-11-25 amendment and `GLOSSARY.md`): a 2-panel About stat bar showing **Public Repository Count** and **Annual Commits**.
2. `specs/feature/2026-12-25-github-telemetry-closeout/` (committed later in `ab4d58b`, marked "Approved; implementation pending"): mandated restoring `OverviewState`, `BackgroundTasks` deferred commit scans, `compute_total_commits`/`refresh_commits`, `/user/repos` all-visibility owned repository counts (`49` fallback), and per-user refresh locks.

If a future task had executed the `2026-12-25` closeout `task.md`/`implementation.md` or the old `2026-11-06` spec, it would have reintroduced private-repository counts on a public profile counter, ~7s cold commit scans, stale `370` deferred responses, and cache-state complexity.

## Decision

`/api/github/overview` is governed **exclusively** by `specs/feature/2026-11-25-about-two-panel-github-telemetry/`:

1. **Repositories** (`total_repos`): `public_repos` from `GET https://api.github.com/users/{username}` — never `/user/repos` or all-visibility owned counts.
2. **Commits** (`total_commits`): `data.user.contributionsCollection.totalCommitContributions` from GraphQL `POST https://api.github.com/graphql` — rolling 365-day commit contributions, never per-repository commit pagination.
3. **Concurrency & timeout:** both calls run concurrently via `asyncio.gather` inside one `httpx.AsyncClient(timeout=6.0)` with `Authorization: Bearer {GITHUB_TOKEN}` when `settings.GITHUB_TOKEN` is non-empty.
4. **Strict `is_mock` rule:** `is_mock=False` only when `GITHUB_TOKEN` is non-empty and both calls return HTTP `200` with valid non-boolean `int` counts and GraphQL has no `errors`. Otherwise the service returns `_load_fallback_overview(username)` atomically (`total_repos: 40`, `total_commits: 370`, `is_mock: true`, HTTP `200`). Live and fixture halves are never mixed, and stale last-good overview payloads are not served as substitutes.
5. **Caching:** `GitHubOverviewResponse` (live or fallback) is stored directly in the shared TTL cache under `overview_{username}` for `CACHE_TTL_SECONDS`. No wrapper state object, background refresh task, or per-user refresh lock.
6. **Retirement of `2026-12-25-github-telemetry-closeout/`:**
   - Its conflicting telemetry requirements (FR-2, FR-3, US-2, V2 telemetry rows, Tasks 1 and 4) are **rejected and retired**.
   - Its non-conflicting **guardrails baseline** (FR-5, V5, V6, Task 3) was already implemented and verified in the codebase and remains in force: Windows-safe `AGENTS.md` §4 commands, real `npm run lint` syntax check, CI running backend `pytest` + `compileall` and frontend `lint` + `vitest` + `build`, and `scripts/verify.ps1` / `scripts/verify.sh`.
   - Its **`project_service.py` transport migration** (FR-1, Task 2) is **not approved as part of telemetry closeout**. Any future refactor of `/api/projects` must be proposed as a fresh, standalone spec and must not alter `/api/github/overview` contracts.

## Consequences & Guardrails

- Never reintroduce any of the following into the overview path: `OverviewState`, `BackgroundTasks` on `get_github_overview`/`get_overview`, `compute_total_commits`, `refresh_commits`, `_refresh_locks`, `COMMIT_FETCH_CONCURRENCY`, `_fallback_total_commits`, `/user/repos` repository counts, `get_owned_repo_count`, `commits_total_*` cache keys, `49` repository fallback, or `5k+`/`< 1,000` stat-bar truncation.
- Overview fallback constants are `40` repositories / `370` commits; the UI displays `'—'` while `overviewData` is nullish and uses `toLocaleString('en-US')` below `10,000` and `k+` at `>= 10,000`.
- `GITHUB_TOKEN` only needs read access to public profile/GraphQL data (e.g., fine-grained PAT with Public Repositories read-only / Metadata: read-only). It does not need private-repository scope or `Contents: read` for commit scanning.
- Historical feature folders (such as `specs/feature/2026-11-06-live-github-telemetry-showcase/`) and pre-2026-12-28 entries in git history describe superseded behavior; never implement from them.
- `backend/app/core/github_transport.py` remains in use by `get_calendar()` and `backend/tests/test_github_transport.py`; its generic pagination helpers (`get_pages`, `parse_next_link`, `parse_last_page`) are retained and are not wired into `get_overview`.
- `get_calendar()` (`GET /api/github/calendar`) is unchanged by this decision.
