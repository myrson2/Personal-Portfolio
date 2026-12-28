# specification.md
## FEAT-ABOUT-TWO-PANEL-TELEMETRY — Two-Panel Proof-of-Work Stat Bar & Accurate GitHub Telemetry

- **Feature ID**: `FEAT-ABOUT-TWO-PANEL-TELEMETRY`
- **Milestone**: Post-M2 maintenance (About section telemetry accuracy & UI refactor)
- **Status**: Implemented — Verified 2026-12-28 (69/69 Pytest passed, 34/34 Vitest passed, clean Vite build, ESLint/syntax check passed)
- **Author / Lead**: Jose Myrson O. Beros
- **Date**: 2026-11-25

---

## Problem Statement

The About section's Proof-of-Work Stat Bar (`AboutSection.jsx` + `GET /api/github/overview`) suffers from four accuracy and UX defects:

1. **Unverified Static Claims**: Two of the four panels (`10 Tech Stacks` and `10x Hackathons`) are hardcoded static strings that cannot be verified from GitHub telemetry and clutter the section.
2. **Inflated Repository Count (Includes Private Repositories)**: `GitHubService.get_overview` calls `GET /user/repos?affiliation=owner&visibility=all` (`_fetch_owned_repo_count`), counting private repositories alongside public ones (returning `44` or `49` instead of the public count). Visitors clicking through to `https://github.com/myrson2` see a different repository count on the public GitHub profile.
3. **Inaccurate & Slow Commit Metric**: `compute_total_commits` paginates `/repos/{owner}/{repo}/commits` across every non-fork public repository (~7.15s on a cold cache), defers execution via `BackgroundTasks`, and serves a static fixture count (`370`) on cold cache misses instead of reporting live annual commit activity.
4. **Cold-Load Flash & Premature `k+` Truncation**: While `overviewData` is `null` on initial page load, `AboutSection.jsx` flashes hardcoded `49` and `5k+`. Once loaded, any commit count `>= 1,000` is truncated via `Math.floor(n / 1000) + 'k+'` (turning `1,850` into `1k+`).

---

## Solution

Replace the 4-column stat bar with a clean, verified **2-panel Proof-of-Work Stat Bar** backed by fast, concurrent GitHub REST + GraphQL telemetry:

1. **Two-Panel Stat Bar (`AboutSection.jsx` + `layout.css`)**:
   - Remove `Tech Stacks` and `Hackathons`.
   - Render exactly two panels in left-to-right order:
     - **Panel 1 (Left)**: `Public Repository Count` labeled **`Repositories`**.
     - **Panel 2 (Right)**: `Annual Commits` labeled **`Commits`**.
   - Use a balanced 2-column grid (`grid-template-columns: repeat(2, 1fr)`) on both desktop and mobile viewports with a single vertical divider between the two panels.
2. **Accurate Public Repository Count (`GET /users/{username}`)**:
   - Read `total_repos` directly from `user["public_repos"]` returned by `GET https://api.github.com/users/{username}` authenticated with `GITHUB_TOKEN`, matching the owner's public GitHub profile repository counter.
3. **Accurate Annual Commits (`POST /graphql` → `contributionsCollection.totalCommitContributions`)**:
   - Query `user(login: $login) { contributionsCollection { totalCommitContributions } }` using the server-side `GITHUB_TOKEN` across GitHub's default rolling 365-day contribution window.
   - Counts all commits authored by the user in the past 365 days across repositories accessible to `GITHUB_TOKEN` (including private work), while `Repositories` stays strictly public.
4. **Concurrent Inline Fetch & Legacy Scanner Purge**:
   - Run `GET /users/{username}` and `POST /graphql` concurrently inline via `asyncio.gather` (~250ms).
   - Require `GITHUB_TOKEN` to be set and **both** upstream calls to succeed for `is_mock: false`; if either fails, return the deterministic fallback fixture (`is_mock: true`, HTTP `200`).
   - Delete all legacy multi-repo REST commit-pagination, `Link`-header counting, and `BackgroundTasks` refresh code.
5. **Exact Formatting, Placeholder State & Browser Cache**:
   - Display `'—'` while `overviewData` is `null` (eliminating the `49` / `5k+` flash).
   - Format counts `< 10,000` as exact locale-formatted integers (e.g., `40`, `370`, `1,420`) and abbreviate only at `>= 10,000` (`10k+`).
   - Persist live overview responses in `localStorage` (`portfolio_overview_cache`) so Render cold starts serve last-known-good metrics before falling back to static defaults (`40` repos / `370` commits).

---

## User Stories

1. As a technical recruiter, I want the About section stat bar to display only verified GitHub metrics (`Repositories` and `Commits`), so that every number on the page is authentic proof of work.
2. As a technical recruiter, I want the `Repositories` count to match the public repository counter on `https://github.com/myrson2`, so that there is no discrepancy when I inspect the profile.
3. As a technical recruiter, I want `Commits` to reflect the developer's rolling 365-day commit output across their work, aligned with the contribution calendar period below.
4. As a visitor, I want `Repositories` positioned on the left and `Commits` on the right in a clean 2-column layout across desktop and mobile viewports.
5. As a visitor, I want commit counts under `10,000` displayed as exact numbers with thousands separators (e.g., `1,420` rather than `1k+`), so that annual activity is communicated with precision.
6. As a visitor on initial page load, I want to see a clean `'—'` placeholder while telemetry is loading rather than a flash of stale hardcoded numbers (`49` / `5k+`).
7. As a repeat visitor during a backend cold start or network outage, I want the browser to display the last-known-good overview stats from `localStorage` (`portfolio_overview_cache`) before resorting to static sample defaults.
8. As a first-time visitor when GitHub is unreachable or `GITHUB_TOKEN` is unset, I want the page to render gracefully using aligned fallback telemetry (`40` repos, `370` commits, `is_mock: true`) with zero errors.
9. As the portfolio owner, I want `GET /api/github/overview` to fetch live metrics inline in ~250ms instead of Serving stale fixture totals while a 7-second background scan runs.
10. As the portfolio owner, I want `GITHUB_TOKEN` kept strictly on the FastAPI backend and never leaked into frontend source or build artifacts.
11. As a maintainer, I want obsolete multi-repo commit pagination and `BackgroundTasks` lock code deleted from `github_service.py`, so that the backend stays lean and easy to test offline.

---

## Functional Requirements

| ID | Requirement |
|----|-------------|
| FR-1 | `AboutSection.jsx` removes the `10 Tech Stacks` and `10x Hackathons` stat items and renders exactly 2 `.stat-item` panels in order: `Repositories` (`total_repos`), then `Commits` (`total_commits`). |
| FR-2 | `.stat-bar` in `layout.css` uses `grid-template-columns: repeat(2, 1fr)` on both desktop (`>= 768px`) and mobile (`< 768px`), preserving `.stat-item:not(:last-child)::after` as the single vertical divider between the two panels. |
| FR-3 | When `overviewData` is `null` or a metric field is `null`/`undefined`, `AboutSection.jsx` renders `'—'` in `.stat-counter` (never hardcoded `49` or `'5k+'`). |
| FR-4 | Counter formatting helper formats integer `n` as `n.toLocaleString('en-US')` when `0 <= n < 10_000` (e.g., `0` → `"0"`, `370` → `"370"`, `1420` → `"1,420"`), and `${Math.floor(n / 1000)}k+` when `n >= 10_000` (e.g., `10000` → `"10k+"`). |
| FR-5 | When `GITHUB_TOKEN` is configured, `GitHubService.get_overview(username)` concurrently executes `GET https://api.github.com/users/{username}` and `POST https://api.github.com/graphql` (`contributionsCollection { totalCommitContributions }`) using server-side `Authorization: Bearer {GITHUB_TOKEN}`. |
| FR-6 | `total_repos` in `GitHubOverviewResponse` is populated strictly from `user["public_repos"]` in the `GET /users/{username}` payload. No call is made to `/user/repos`. |
| FR-7 | `total_commits` in `GitHubOverviewResponse` is populated strictly from `data.user.contributionsCollection.totalCommitContributions` in the GraphQL response (rolling 365-day window). |
| FR-8 | `GitHubService.get_overview(username)` returns `is_mock=False` **only** when `GITHUB_TOKEN` is non-empty and both the REST user fetch and GraphQL commit fetch succeed with valid integer counts. On missing token, non-200 status, GraphQL `errors`, missing `user`/`public_repos`/`totalCommitContributions`, timeout, or network error, it returns `_load_fallback_overview(username)` with `is_mock=True` and HTTP `200`. |
| FR-9 | Every `GitHubOverviewResponse` (live or fallback) is cached in the shared in-memory `TTLCache` under `overview_{username}` for `CACHE_TTL_SECONDS`. |
| FR-10 | Legacy helpers and state are deleted: `_fetch_owned_repo_count`, `_fetch_repos`, `_count_repo_commits`, `compute_total_commits`, `refresh_commits_background`, `_fallback_total_commits`, `_refresh_locks`, `parse_next_link`, `parse_last_page`, `COMMIT_FETCH_CONCURRENCY`, `commits_total_*` cache keys, and the `BackgroundTasks` parameter on `get_github_overview` / `GitHubService.get_overview`. |
| FR-11 | `backend/app/fixtures/github_overview_fallback.json` and the static client fallback in `frontend/src/services/api.js` use `total_repos: 40` and `total_commits: 370`. |
| FR-12 | `fetchGitHubOverview(username)` in `frontend/src/services/api.js` caches live responses (`is_mock === false`) in `localStorage` under `portfolio_overview_cache` (keyed or matched by `username`). When the backend returns `is_mock === true` or the fetch fails, `fetchGitHubOverview` serves the matching `localStorage` entry (`is_mock: true`) if present, else returns the static fallback (`total_repos: 40, total_commits: 370, is_mock: true`). |

---

## Non-Functional Requirements

- **Security**: `GITHUB_TOKEN` is read exclusively from backend environment settings (`app/core/config.py`) and never appears in `frontend/src/`, `frontend/dist/`, or committed `.env.example` files.
- **Performance**: Uncached live overview completes in a single parallel round-trip (~200–400ms vs. ~7.15s previously), bounded by a `6.0s` `httpx.AsyncClient` timeout; cached reads remain `< 1ms`.
- **Resilience**: `GET /api/github/overview` always returns HTTP `200` with a valid `GitHubOverviewResponse` envelope; `localStorage` access is wrapped in `try/catch` so private-browsing or quota errors never crash React.
- **Accessibility & Design System**: Preserves the 70/30/20 palette, monospace `.stat-counter` typography, WCAG 2.1 AA contrast, and single-column editorial stacking below `768px` (with the 2-panel stat bar remaining side-by-side inside the right/stacked content column).
- **Scope Discipline**: Introduces zero new dependencies, databases, ORMs, cookies, or endpoints; preserves the existing `GitHubOverviewResponse` Pydantic schema so `ProfileHeader` (`status`) and `AboutSection` remain compatible.

---

## Out of Scope

- Changes to `GET /api/github/calendar` (`GitHubCalendarGrid`) or `GET /api/projects` (`ProjectsSection`).
- Adding new fields or breaking field names on `GitHubOverviewResponse` (`total_repos` and `total_commits` field names are preserved in the JSON contract).
- Per-year historical selector UI or multi-year commit breakdowns.

---

## Further Notes & Recorded Sign-Offs

- **Grilling Session (2026-11-25)**: Decisions Q1–Q10 settled via `/mattpocock-skills:grill-with-docs` (`grilling` + `domain-modeling`):
  - **Q1**: `Repositories` uses `user.public_repos` from `GET /users/{username}`.
  - **Q2**: `Commits` uses GraphQL `contributionsCollection.totalCommitContributions` (rolling 365-day window).
  - **Q3**: 2 panels ordered `Repositories` (left) then `Commits` (right) in a 2-column grid.
  - **Q4**: Exact locale-formatted counts below `10,000`; `k+` abbreviation only at `>= 10,000`.
  - **Q5**: Fallback fixtures updated to `total_repos: 40`, `total_commits: 370`.
  - **Q6**: `Annual Commits` includes all commits authored in the rolling year returned by authenticated `totalCommitContributions` (public + private repos readable by `GITHUB_TOKEN`), while `Repositories` stays strictly public.
  - **Q7**: Concurrent inline fetch (`GET /users/{username}` + `POST /graphql`); both must succeed for `is_mock: false`; legacy REST pagination & `BackgroundTasks` scanner deleted.
  - **Q8**: Render `'—'` when `overviewData` is `null`; cache live overview payloads in `localStorage` (`portfolio_overview_cache`).
  - **Q9**: Developer sign-off recorded to amend `specs/constitution.md`, `specs/tech-stack.md`, and `AGENTS.md` from the 4-column stat bar to the 2-panel Proof-of-Work Stat Bar.
  - **Q10**: Spec triad + ground-truth doc updates delivered first prior to code execution.
- **Domain Glossary**: Canonical definitions for `Public Repository Count`, `Annual Commits`, and `Proof-of-Work Stat Bar` recorded in [`GLOSSARY.md`](file:///C:/Users/JoseMyrsonOBeros/Documents/Projects/Personal-Portfolio/GLOSSARY.md).
