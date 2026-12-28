# validation.md
## FEAT-ABOUT-TWO-PANEL-TELEMETRY — Two-Panel Proof-of-Work Stat Bar & Accurate GitHub Telemetry

- **Feature ID**: `FEAT-ABOUT-TWO-PANEL-TELEMETRY`
- **Milestone**: Post-M2 maintenance
- **Date**: 2026-11-25
- **Status**: Approved — Implemented & Verified (69/69 Pytest passed, 34/34 Vitest passed, clean Vite build, `npm run lint` passed, 2026-12-28)

---

## Automated Test Matrix

### Backend (`pytest`)

All backend tests run fully offline with `GITHUB_TOKEN` mocked or `httpx` stubbed/transport-mocked.

| # | Test | Scenario | Pass Criteria |
|---|------|----------|--------------|
| 1 | `test_overview_fallback_mode` | `GITHUB_TOKEN == ""` | HTTP `200`, `total_repos == 40`, `total_commits == 370`, `is_mock is True`, `cached_at` present. |
| 2 | `test_overview_caching_behavior` | Two sequential `GET /api/github/overview` calls | Both return HTTP `200` with identical `cached_at` from `TTLCache`. |
| 3 | `test_live_overview_fetches_public_repos_and_annual_commits` | Valid `GITHUB_TOKEN`, mocked `GET /users/myrson2` (`public_repos: 38`) + `POST /graphql` (`totalCommitContributions: 612`) | `total_repos == 38`, `total_commits == 612`, `is_mock is False`; zero requests to `/user/repos` or `/repos/.../commits`. |
| 4 | `test_live_overview_warm_cache_skips_upstream` | `overview_myrson2` already in `TTLCache` | Returns cached response immediately without invoking HTTP client. |
| 5 | `test_overview_falls_back_when_graphql_errors` | REST returns `200`, GraphQL returns `200` with `{"errors": [{"message": "Bad credentials"}]}` or `401`/`429` | Returns fallback fixture (`total_repos == 40`, `total_commits == 370`, `is_mock is True`); never mixes live `total_repos` with fixture `total_commits`. |
| 6 | `test_overview_falls_back_when_rest_user_fails` | REST returns `404`/`500` or times out, GraphQL returns `200` | Returns fallback fixture (`is_mock is True`), HTTP `200`, and caches fallback in `TTLCache`. |
| 7 | Full backend suite | `cd backend && .\.venv\Scripts\python.exe -m pytest -q` | All backend tests pass with 0 regressions across projects, calendar, contact, health, and CORS. |

### Frontend (`Vitest` + `Vite Build` + `ESLint`)

| # | Test | Scenario | Pass Criteria |
|---|------|----------|--------------|
| 1 | Two-panel Proof-of-Work Stat Bar | Render `<AboutSection overviewData={{ total_repos: 38, total_commits: 612, is_mock: false }} />` | `Repositories` (`38`) appears before `Commits` (`612`); `Tech Stacks`, `10`, `Hackathons`, and `10x` are absent from the DOM. |
| 2 | Loading placeholder (`overviewData === null`) | Render `<AboutSection overviewData={null} />` | Both `.stat-counter` elements display `'—'`; neither `49` nor `5k+` appears. |
| 3 | Exact formatting below `10,000` | Render with `total_commits: 0`, `370`, `1420`, `9999` | Displays `"0"`, `"370"`, `"1,420"`, and `"9,999"` respectively (never `"1k+"` or `"9k+"`). |
| 4 | `k+` abbreviation at `>= 10,000` | Render with `total_commits: 10000` and `12850` | Displays `"10k+"` and `"12k+"`. |
| 5 | Fallback telemetry notice | Render with `is_mock: true` vs `is_mock: false` | Renders `* Displaying sample telemetry (fallback mode)` when `is_mock: true` and hides it when `is_mock: false`. |
| 6 | `fetchGitHubOverview` `localStorage` resilience | Live fetch (`is_mock: false`) followed by failed fetch or `is_mock: true` backend response | Live fetch writes `portfolio_overview_cache`; subsequent cold/failed fetch returns cached counts with `is_mock: true`; empty `localStorage` + failed fetch returns `{ total_repos: 40, total_commits: 370, is_mock: true }`. |
| 7 | Lint, test & production bundle | `cd frontend && npm run lint && npm test -- --run && npm run build` | 0 ESLint errors, all Vitest suites pass, clean `dist/` production bundle, and `grep` for `GITHUB_TOKEN` in `frontend/` returns 0 matches. |

---

## Constitution Compliance Matrix

| Constitutional Invariant | Status | Verification Plan |
|-------------------------|--------|-------------------|
| **70/30/20 Design System & Monospace Counters** | Verified | `.stat-counter` retains monospace typography (`Courier Prime`, `color: #111827` on white); 2-column `.stat-bar` preserves hairline top border and single `1px` vertical divider. |
| **Two-Column Asymmetrical Editorial Layout** | Verified | Browser CDP geometry checks: `About` label anchored left on `1280px` (`label.right 346.5 <= content.left 378.5`) and stacked above content on `375px` (`content.top 1116 > label.top 1066`), with 2 equal-width panels side-by-side at both widths. |
| **Zero Client Secret Leakage** | Verified | `GITHUB_TOKEN` stays exclusively in backend env/`app/core/config.py`; REST + GraphQL run server-side; 0 matches for `GITHUB_TOKEN`/`ghp_`/`github_pat_` across `frontend/` (excluding `node_modules`) and `.env.example` values remain empty. |
| **Upstream Resilience & Mock Fallbacks** | Verified | Concurrent upstream calls degrade atomically to `github_overview_fallback.json` (`HTTP 200`, `40`/`370`, `is_mock: true`) on backend (never mixing live/fixture halves) and `localStorage` → static fallback on frontend, all `localStorage` calls guarded by `try/catch`. |
| **In-Memory TTL Cache (15–60 min)** | Verified | `overview_{username}` stores `GitHubOverviewResponse` directly in shared `TTLCache` (`CACHE_TTL_SECONDS`); warm `get_overview` reads measured at `~0.01ms` (`< 1ms`). |
| **Scope Discipline** | Verified | Zero new packages, databases, auth mechanisms, or 3D libraries introduced; `compute_total_commits`, `refresh_commits`, `OverviewState`, `_fallback_total_commits`, `_refresh_locks`, and `BackgroundTasks` removed from overview path. |

---

## Manual QA Runbook (Post-Implementation)

1. **Start Backend (`port 8001`)**:
   ```powershell
   cd backend
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8001
   ```
2. **Verify Live Overview Endpoint** (with valid `GITHUB_TOKEN` in `backend/.env`):
   ```powershell
   curl http://localhost:8001/api/github/overview?username=myrson2
   ```
   - Confirm `is_mock: false`, `total_repos` matches the public repository count on `https://github.com/myrson2`, `total_commits` matches rolling 365-day commit contributions, and response time on cold start is `< 1s`.
3. **Verify Fallback Mode** (temporarily unset/invalidate `GITHUB_TOKEN` and restart):
   - Confirm HTTP `200` with `is_mock: true`, `total_repos: 40`, `total_commits: 370`.
4. **Responsive UI Check (`localhost:5173`)**:
   - Inspect `#about` at **1200px+** (desktop) and **375px** (mobile):
     - Confirm only 2 panels (`Repositories` on left, `Commits` on right) with a single vertical divider between them.
     - Confirm `'—'` displays briefly on throttled network reload instead of `49` / `5k+`.
     - Confirm `localStorage.getItem('portfolio_overview_cache')` is populated after a live load.

---

## Acceptance Criteria Checklist

- [x] `Tech Stacks` and `Hackathons` panels are completely removed from `AboutSection.jsx`.
- [x] `AboutSection.jsx` renders 2 panels (`Repositories` left, `Commits` right) in a 2-column grid at `375px` and `1200px+`.
- [x] `GET /api/github/overview` sets `total_repos` from `GET /users/{username}` (`public_repos`) and `total_commits` from GraphQL `contributionsCollection.totalCommitContributions`.
- [x] Legacy multi-repo commit pagination, `/user/repos` private count, and `BackgroundTasks` refresh code are deleted from `backend/app/services/github_service.py`.
- [x] Cold-load flash (`49` / `5k+`) is replaced by `'—'`, counts `< 10,000` render exact locale-formatted numbers, and `localStorage` (`portfolio_overview_cache`) caches live overview responses.
- [x] All backend `pytest` suites, frontend `Vitest` suites, `npm run lint`, and `npm run build` pass with zero errors.

---

## Verification Evidence (2026-12-28)

- **Backend `pytest`** (`uv run python -m pytest tests -q`): **69/69 passed** (`test_github_overview.py` covers rows 1–2; rewritten `test_github_live.py` covers rows 3–6 plus strict non-boolean integer checks, `6.0s` timeout, Bearer headers, concurrency proof, zero `/user/repos` or `/commits` calls, and calendar preservation).
- **Frontend** (`npm run lint`, `npm test -- --run`, `npm run build`): lint passed; **34/34 Vitest tests passed** across 6 files (`AboutSection.test.jsx` has 18 tests); Vite production build succeeded cleanly.
- **Live Server Smoke (`port 8001`, real `GITHUB_TOKEN` from `backend/.env`)**:
  - `GET /api/health` → `200`, `GET /docs` → `200`.
  - Cold `GET /api/github/overview?username=myrson2` → `200`, `is_mock: false`, `total_repos: 45`, `total_commits: 407`.
  - Cross-checked unauthenticated `https://api.github.com/users/myrson2` → `public_repos = 45` (**exact match**).
  - Warm `get_overview` cache read → `~0.01ms`; `cached_at` unchanged across cached calls.
- **Fallback Server Smoke** (`GITHUB_TOKEN=""` via process env override, `.env` untouched): `GET /api/github/overview?username=myrson2` → `200`, `total_repos: 40`, `total_commits: 370`, `is_mock: true`.
- **Real Browser Layout Check (headless Edge via CDP, Vite proxy → live backend)**:
  - At `375px` and `1280px`: exactly 2 `.stat-item` panels (`Repositories` then `Commits`), equal-width side-by-side columns (`167.5px 167.5px` at `375px`, `348px 348px` at `1280px`), single `1px` divider on Panel 1 only, monospace `.stat-counter` rendering live `45` / `407` with no fallback notice.
  - `localStorage.getItem('portfolio_overview_cache')` populated with the live `45` / `407` response after page load.
