# Implementation Context & Historical Record

- **Current Milestone**: Post-M2 maintenance (About 2-panel GitHub telemetry verified; GitHub overview closeout conflict resolved)
- **Active Feature ID**: `FEAT-ABOUT-TWO-PANEL-TELEMETRY`
- **Previous Features**: `FEAT-M1-CORE-SHOWCASE`, `FEAT-M2-LIVE-CONTACT-GATEWAY`, `FEAT-M2-PROJECT-DEEP-DIVE`, `FEAT-M2-CICD`, `FEAT-M1-GITHUB-LIVE` (overview telemetry superseded), `FEAT-M2-CLOSEOUT-RELEASE`, `FEAT-PROJECTS-OWNED-REPOS`, `FEAT-PROJECTS-FRONTEND-REFACTOR`
- **Status**: Implemented & verified locally — backend 69/69 pytest; frontend 34/34 Vitest, `npm run lint` and clean Vite build pass; live GitHub smoke (`45` public repos / `407` annual commits, `is_mock: false`) verified 2026-12-28
- **Completed At**: 2026-12-28 (overview telemetry); 2026-11-25 (projects backend & frontend)
- **Author / Lead**: Jose Myrson O. Beros

---

## 1. Executive Summary

Milestone 1 established the foundational monorepo (`/frontend` and `/backend`) delivering an interactive retro developer portfolio. Grounded in `specs/constitution.md`, the platform integrates an asymmetrical two-column layout, retro pixel-art aesthetic (70/30/20 palette rule), stat counters, project cards, an RTL infinite certifications carousel, an interactive 53-week GitHub contribution heat map, and a FastAPI caching proxy.

Milestone 2 added live Resend contact delivery (`FEAT-M2-LIVE-CONTACT-GATEWAY`) and the five-tab project case-study modal (`FEAT-M2-PROJECT-DEEP-DIVE`).

**Latest Delivery — Two-Panel About GitHub Telemetry (`FEAT-ABOUT-TWO-PANEL-TELEMETRY`, verified 2026-12-28):**
1. `GET /api/github/overview` fetches `total_repos` strictly from `public_repos` on `GET /users/{username}` and `total_commits` strictly from GraphQL `contributionsCollection.totalCommitContributions` (rolling 365 days), concurrently via `asyncio.gather` inside `httpx.AsyncClient(timeout=6.0)` with Bearer auth. Never calls `/user/repos` for overview or paginates per-repository commits.
2. `is_mock` is `false` only when `GITHUB_TOKEN` is set and both calls return HTTP `200` with valid non-boolean `int` values and GraphQL has no `errors`. Any failure returns `github_overview_fallback.json` atomically (`total_repos: 40`, `total_commits: 370`, `is_mock: true`, HTTP `200`) — never mixing live/fixture halves or serving stale last-good overview values.
3. `GitHubOverviewResponse` is cached directly under `overview_{username}` in the shared TTL cache. Deleted `OverviewState`, `compute_total_commits`, `refresh_commits`, `_fallback_total_commits`, `_refresh_locks`, `COMMIT_FETCH_CONCURRENCY`, `commits_total_*` keys, and `BackgroundTasks` from the overview endpoint and service.
4. About stat bar renders 2 panels (`Repositories`, `Commits`) in a `repeat(2, 1fr)` grid with a single divider. Nullish values render `'—'` (no `49` / `5k+` cold-load flash); counts `< 10,000` use `toLocaleString('en-US')` and `>= 10,000` use `k+`. Frontend caches live responses in `localStorage` (`portfolio_overview_cache`) and falls back to matching cached username (`is_mock: true`) then static `40`/`370` on mock/error. Fallback notice: `* Displaying sample telemetry (fallback mode)` when `is_mock: true`.
5. **Spec retirement & supersession (2026-12-28, user-approved):** deleted the conflicting `specs/feature/2026-12-25-github-telemetry-closeout/` folder (its non-telemetry CI/lint/verify guardrails were already in the codebase and remain active; its `project_service.py` transport refactor is not approved as part of telemetry). Added [ADR-0001](../docs/adr/0001-github-overview-public-repos-and-annual-commits.md) and amendment log entry in `specs/constitution.md`. The `FEAT-M1-GITHUB-LIVE` telemetry bullets below are **superseded historical record — never implement from them**.

**Previous Delivery — Projects Section Frontend Tabular Refactor (`FEAT-PROJECTS-FRONTEND-REFACTOR`, 2026-11-25):**
1. `ProjectsSection.jsx` now renders a clean, scannable editorial tabular list directly wired to `fetchProjects()` from `/api/projects`.
2. Each row displays the repository name on the left (`.compact-project-name`), repository description in italic text with the derived language badge (`[ Language ]`) positioned underneath in the center (`.compact-project-body`), and a minimal `<Github />` icon button on the right redirecting to `html_url` in a new tab. When description or language is null, it is cleanly omitted without filler or guessed values.
3. Offline & cold-start resilience: successful `/api/projects` responses are saved to `localStorage` (`portfolio_projects_cache`). If the backend is cold-starting or offline, cached projects are displayed immediately. If no cache exists, a clean empty placeholder is shown with zero invented projects.
4. Purged dead code: deleted `ProjectDeepDiveModal.jsx`, `ProjectDeepDiveModal.test.jsx`, `FALLBACK_PROJECTS`, `fetchProjectDetails()`, and unused `.deep-dive-*` / `.featured-project-*` styles, reducing production JS bundle from 200.17 kB to 179.25 kB.
5. All 18 Vitest frontend tests and 38 backend Pytest tests pass cleanly; Vite production build succeeds with 0 errors.

**Previous Delivery — GitHub-Sourced Projects Backend (`FEAT-PROJECTS-OWNED-REPOS`, 2026-11-25):**
1. `GET /api/projects` now returns `{ projects: [{name, language, description, html_url}], is_mock, source: "live"|"snapshot"|"fixture", cached_at }`. Items are strict (`extra="forbid"`) and exactly 4 fields.
2. Source of truth is the authenticated `GET /user/repos?affiliation=owner&visibility=all`, filtered to `owner.login == myrson2`, public, non-fork and non-archived. The top 5 are chosen by stars (ties broken by latest push). `language` is GitHub's derived primary language, `null` when absent, never guessed.
3. Fallback chain: live → on-disk last-known-good snapshot (`PROJECTS_SNAPSHOT_PATH`, default `backend/data/projects_snapshot.json`, gitignored, atomic write) → committed empty fixture. All responses are TTL-cached.
4. Removed: `GET /api/projects/{slug}`, the case-study models, the curated order and slug map, `projects_data.json` (invented stacks/metrics), and the unused `fetch_repo_meta`.
5. The frontend is unchanged. `ProjectsSection` is still hardcoded and `fetchProjects()` is unused, so the old showcase stays visible until the frontend refactor. The deep-dive modal's detail call now 404s and uses its client fallback.

**Historical Record (superseded for overview telemetry on 2026-12-28 — see ADR-0001) — Live GitHub Telemetry + Showcase (`FEAT-M1-GITHUB-LIVE`):**
> Bullets 1, 2, and 7 below (`/user/repos` counts, background commit refresh, `49` snapshot) are **retired**. Only the curated showcase / eMSME / Vercel / Render notes remain relevant context.
1. **Live overview telemetry**: `GET /api/github/overview` now reads `total_repos` from the authenticated `GET /user/repos?visibility=all&affiliation=owner` endpoint, so private repositories are included when the token can read them (falling back to `public_repos` from `GET /users/{username}`). `total_commits` remains the sum of all non-fork public repositories. `is_mock` is `false` on a live GitHub response.
2. **Background commit refresh**: the expensive commit scan runs in FastAPI `BackgroundTasks` after the response. The first uncached request serves the last-known fixture value immediately; the recomputed total is cached and patched into the overview cache for subsequent requests. A per-username lock prevents duplicate concurrent scans, and commit pages are fetched with bounded concurrency (`5`).
3. **Resilient fallback**: missing token, `401/403/429`, timeout, malformed JSON, or a failed upstream call returns the deterministic fixture with `is_mock: true`, HTTP `200`, and a cached result.
4. **Curated showcase corrected**: featured projects are now **eMSME** (`myrson2/eMSME`) and **ColorGame** (`myrson2/ColorGame`). The retired `smartstock-ai`, `depths-descents`, and `equiptrack` references were removed from backend fixtures, backend tests, frontend fallbacks, and project UI tests.
5. **eMSME case study**: added the full five-tab fixture (overview/metrics, architecture, challenges, rationale, simulated sandbox) alongside the existing ColorGame case study.
6. **Deployment fixes**: `frontend/vercel.json` now preserves the `/api` prefix (`https://personal-portfolio-c6mp.onrender.com/api/$1`), and `render.yaml` uses the actual `CACHE_TTL_SECONDS` setting and declares `GITHUB_TOKEN` as a dashboard-injected secret.
7. **Verified live snapshot (2026-11-06)**: **49 total repositories** (40 public + 9 private), **370 public non-fork commits**, `is_mock: false`, first live scan `7.15s`, cached read `0.05ms`.

**Latest Documentation Closeout — Milestone 2 Closeout & Release Readiness (`FEAT-M2-CLOSEOUT-RELEASE`):** Recorded the merge-conflict decisions, token rotation and redeploy sequence, scheduler deferral (roadmap + constitution amendment with sign-off), and documentation hygiene fixes. No runtime source, CI config, or secret was changed by this feature.

---

## 2. Implementation Inventory

### Ground-Truth Specifications
- [`specs/constitution.md`](file:///C:/Users/merss/Personal-Portfolio/specs/constitution.md): Architectural non-negotiables & 70/30/20 design system rules.
- [`specs/mission.md`](file:///C:/Users/merss/Personal-Portfolio/specs/mission.md): Product charter, persona workflows, and KPIs.
- [`specs/tech-stack.md`](file:///C:/Users/merss/Personal-Portfolio/specs/tech-stack.md): Stack matrix, boundary diagrams, and component tree.
- [`specs/roadmap.md`](file:///C:/Users/merss/Personal-Portfolio/specs/roadmap.md): Phased roadmap across Milestones 1, 2, and 3.
- [`docs/adr/0001-github-overview-public-repos-and-annual-commits.md`](../docs/adr/0001-github-overview-public-repos-and-annual-commits.md): Locked overview telemetry decision and retirement record for `2026-12-25-github-telemetry-closeout`.
- [`README.md`](file:///C:/Users/merss/Personal-Portfolio/README.md): Developer-facing overview, setup, API reference, and deployment guide (updated 2026-11-19 to match the closeout plan).

### Feature Specification Triads
- **Milestone 1 Core Showcase**:
  - [`specs/feature/2026-11-03-milestone-1-core-showcase/specification.md`](file:///C:/Users/merss/Personal-Portfolio/specs/feature/2026-11-03-milestone-1-core-showcase/specification.md)
  - [`specs/feature/2026-11-03-milestone-1-core-showcase/implementation.md`](file:///C:/Users/merss/Personal-Portfolio/specs/feature/2026-11-03-milestone-1-core-showcase/implementation.md)
  - [`specs/feature/2026-11-03-milestone-1-core-showcase/validation.md`](file:///C:/Users/merss/Personal-Portfolio/specs/feature/2026-11-03-milestone-1-core-showcase/validation.md)
- **Milestone 2 Live Contact Gateway**:
  - [`specs/feature/2026-11-03-live-contact-gateway/specification.md`](file:///C:/Users/merss/Personal-Portfolio/specs/feature/2026-11-03-live-contact-gateway/specification.md)
  - [`specs/feature/2026-11-03-live-contact-gateway/implementation.md`](file:///C:/Users/merss/Personal-Portfolio/specs/feature/2026-11-03-live-contact-gateway/implementation.md)
  - [`specs/feature/2026-11-03-live-contact-gateway/validation.md`](file:///C:/Users/merss/Personal-Portfolio/specs/feature/2026-11-03-live-contact-gateway/validation.md)
- **Milestone 2 Project Deep Dive Modals**:
  - [`specs/feature/2026-11-03-project-deep-dive-modals/specification.md`](file:///C:/Users/merss/Personal-Portfolio/specs/feature/2026-11-03-project-deep-dive-modals/specification.md)
  - [`specs/feature/2026-11-03-project-deep-dive-modals/implementation.md`](file:///C:/Users/merss/Personal-Portfolio/specs/feature/2026-11-03-project-deep-dive-modals/implementation.md)
  - [`specs/feature/2026-11-03-project-deep-dive-modals/validation.md`](file:///C:/Users/merss/Personal-Portfolio/specs/feature/2026-11-03-project-deep-dive-modals/validation.md)
- **Live GitHub Telemetry + Showcase (historical — overview rules superseded; banners applied 2026-12-28)**:
  - [`specs/feature/2026-11-06-live-github-telemetry-showcase/specification.md`](file:///C:/Users/merss/Personal-Portfolio/specs/feature/2026-11-06-live-github-telemetry-showcase/specification.md)
  - [`specs/feature/2026-11-06-live-github-telemetry-showcase/implementation.md`](file:///C:/Users/merss/Personal-Portfolio/specs/feature/2026-11-06-live-github-telemetry-showcase/implementation.md)
  - [`specs/feature/2026-11-06-live-github-telemetry-showcase/validation.md`](file:///C:/Users/merss/Personal-Portfolio/specs/feature/2026-11-06-live-github-telemetry-showcase/validation.md)
- **Milestone 2 Closeout & Release Readiness**:
  - [`specs/feature/2026-11-19-milestone-2-closeout-and-release-readiness/specification.md`](file:///C:/Users/merss/Personal-Portfolio/specs/feature/2026-11-19-milestone-2-closeout-and-release-readiness/specification.md)
  - [`specs/feature/2026-11-19-milestone-2-closeout-and-release-readiness/implementation.md`](file:///C:/Users/merss/Personal-Portfolio/specs/feature/2026-11-19-milestone-2-closeout-and-release-readiness/implementation.md)
  - [`specs/feature/2026-11-19-milestone-2-closeout-and-release-readiness/validation.md`](file:///C:/Users/merss/Personal-Portfolio/specs/feature/2026-11-19-milestone-2-closeout-and-release-readiness/validation.md)
- **GitHub-Sourced Projects Backend**:
  - `specs/feature/2026-11-25-owned-repo-projects-backend/specification.md`
  - `specs/feature/2026-11-25-owned-repo-projects-backend/implementation.md`
  - `specs/feature/2026-11-25-owned-repo-projects-backend/validation.md`
- **About Two-Panel GitHub Telemetry (current authority for `/api/github/overview` and About stat bar)**:
  - [`specs/feature/2026-11-25-about-two-panel-github-telemetry/specification.md`](specs/feature/2026-11-25-about-two-panel-github-telemetry/specification.md)
  - [`specs/feature/2026-11-25-about-two-panel-github-telemetry/implementation.md`](specs/feature/2026-11-25-about-two-panel-github-telemetry/implementation.md)
  - [`specs/feature/2026-11-25-about-two-panel-github-telemetry/validation.md`](specs/feature/2026-11-25-about-two-panel-github-telemetry/validation.md)
- **Retired / deleted**: `specs/feature/2026-12-25-github-telemetry-closeout/` (deleted 2026-12-28; see [ADR-0001](../docs/adr/0001-github-overview-public-repos-and-annual-commits.md)). Never recreate it from git history.

### Backend Gateway (`/backend`)
- [`backend/app/services/github_service.py`](backend/app/services/github_service.py): `get_overview` runs concurrent `GET /users/{username}` (`public_repos`) and GraphQL `totalCommitContributions` in `httpx.AsyncClient(timeout=6.0)`; caches `GitHubOverviewResponse` directly under `overview_{username}` (and `calendar_{username}` for calendar). No `OverviewState`, `refresh_commits`, `compute_total_commits`, or refresh locks. (`_headers()` and `GITHUB_API` remain exported for `project_service.py`.)
- [`backend/app/services/project_service.py`](backend/app/services/project_service.py): Top public non-fork non-archived repos owned by `GITHUB_USERNAME` from `/user/repos` (`projects_list` cache, snapshot → fixture fallback); imports `GITHUB_API` and `_headers` from `github_service`.
- [`backend/app/models/project.py`](backend/app/models/project.py): Strict 4-field `ProjectItem` (`name`, `language`, `description`, `html_url`) and `ProjectsResponse` (`extra="forbid"`).
- [`backend/app/api/endpoints/github.py`](backend/app/api/endpoints/github.py): Thin async `GET /api/github/overview` and `GET /api/github/calendar` handlers; **no `BackgroundTasks`**.
- [`backend/app/api/endpoints/projects.py`](backend/app/api/endpoints/projects.py): Async `GET /api/projects` list handler (`GET /api/projects/{slug}` was removed in `FEAT-PROJECTS-OWNED-REPOS`).
- [`backend/app/fixtures/projects_fallback.json`](backend/app/fixtures/projects_fallback.json): Committed fallback list for `/api/projects` when neither live fetch nor on-disk snapshot is available.
- [`backend/app/fixtures/github_overview_fallback.json`](backend/app/fixtures/github_overview_fallback.json): Deterministic sample telemetry fallback (`40` public repos / `370` annual commits, `is_mock: true`).
- [`backend/app/core/config.py`](backend/app/core/config.py): `GITHUB_TOKEN`, `GITHUB_USERNAME`, `CACHE_TTL_SECONDS` settings.
- [`backend/app/core/cache.py`](backend/app/core/cache.py): In-memory `TTLCache` shared by GitHub and projects services.
- [`backend/app/core/github_transport.py`](backend/app/core/github_transport.py): Shared transport used by `get_calendar()` and tested by `test_github_transport.py`; not used by `get_overview`.
- [`backend/tests/test_projects.py`](backend/tests/test_projects.py): Covers top-5 selection/filtering, snapshot/fixture fallback, and cache behavior for `/api/projects`.
- [`backend/tests/test_github_live.py`](backend/tests/test_github_live.py): Offline `httpx.MockTransport` tests proving concurrency, Bearer headers, `6.0s` timeout, zero `/user/repos` or commit-scan calls, warm cache short-circuit, atomic `40`/`370` fallback across GraphQL/REST failure matrices, TTL caching of fallbacks, and calendar mapping.
- [`backend/tests/test_github_overview.py`](backend/tests/test_github_overview.py): Forces fixture mode even when a local token is present; verifies `40`/`370` fallback shape and cache stability.
- [`backend/tests/test_github_calendar.py`](backend/tests/test_github_calendar.py): Forces deterministic fallback for calendar tests.
- [`backend/.env.example`](backend/.env.example): Placeholder-only `GITHUB_TOKEN=`, `CACHE_TTL_SECONDS`, and Resend keys.

### Frontend Application (`/frontend`)
- [`frontend/src/components/Projects/ProjectsSection.jsx`](frontend/src/components/Projects/ProjectsSection.jsx): Clean tabular project list wired to `fetchProjects()` with `localStorage` caching (`portfolio_projects_cache`).
- [`frontend/src/services/api.js`](frontend/src/services/api.js): `fetchGitHubOverview` caches only live (`is_mock: false`) responses in `localStorage` (`portfolio_overview_cache`); on `is_mock: true`, non-200, or network error it returns username-matched cached data with `is_mock: true`, else static `{ total_repos: 40, total_commits: 370, is_mock: true, ... }`. All `localStorage` access is `try/catch`-guarded.
- [`frontend/src/components/About/AboutSection.jsx`](frontend/src/components/About/AboutSection.jsx): 2-panel stat bar (`Repositories`, `Commits`); `'—'` for nullish values, `toLocaleString('en-US')` below `10,000`, `k+` at `>= 10,000`; shows `* Displaying sample telemetry (fallback mode)` only when `overviewData?.is_mock` is true.
- `frontend/src/components/Modals/ProjectDeepDiveModal.jsx` and its test: **deleted** in `FEAT-PROJECTS-FRONTEND-REFACTOR` (case-study modal is retired).
- [`frontend/src/__tests__/ProjectsSection.test.jsx`](frontend/src/__tests__/ProjectsSection.test.jsx): Verifies tabular project list rendering and empty/offline states.
- [`frontend/src/__tests__/AboutSection.test.jsx`](frontend/src/__tests__/AboutSection.test.jsx): 18 tests covering `formatStatCount` (`'—'`, `0`, `1,420`, `9,999`, `10k+`, `12k+`), 2-panel order/absence of `Tech Stacks` & `Hackathons`, fallback notice, and `fetchGitHubOverview` `localStorage` caching, username matching, static `40`/`370` fallback, and storage-error resilience.

### Deployment & Configuration
- [`frontend/vercel.json`](file:///C:/Users/merss/Personal-Portfolio/frontend/vercel.json): Vite build settings plus `/api/(.*)` → `https://personal-portfolio-c6mp.onrender.com/api/$1` rewrite.
- [`render.yaml`](file:///C:/Users/merss/Personal-Portfolio/render.yaml): Docker web service, `GITHUB_USERNAME=myrson2`, dashboard-injected `GITHUB_TOKEN`/`RESEND_API_KEY`, `CACHE_TTL_SECONDS=900`, health check `/api/health`.
- [`.github/workflows/ci-cd.yml`](file:///C:/Users/merss/Personal-Portfolio/.github/workflows/ci-cd.yml): CI/CD workflow; backend test env now uses the static `CACHE_TTL_SECONDS: "900"` key instead of the retired `CACHE_TTL` secret.
- [`backend/Dockerfile`](file:///C:/Users/merss/Personal-Portfolio/backend/Dockerfile): Python 3.12 image, `uv` dependency install, Uvicorn on port 8000.
- [`backend/.dockerignore`](file:///C:/Users/merss/Personal-Portfolio/backend/.dockerignore): Excludes `.env*`, `.venv`, Python caches, and tests from the Docker build context so local secrets are never baked into an image.

---

## 3. Key Architectural & Design Decisions

1. **Live-first with snapshot fallback**:
   - GitHub is the source of truth when the token and network are healthy. Every failure path returns the same Pydantic contract with `is_mock: true`, so the React header never has to special-case offline data.
2. **Concurrent REST + GraphQL overview telemetry (locked by ADR-0001, no background scans)**:
   - `GET /users/{username}` (`public_repos`) and GraphQL `totalCommitContributions` run concurrently via `asyncio.gather` inside `httpx.AsyncClient(timeout=6.0)`. Cold requests complete in ~1.5–2.4s without any background refresh pass.
   - `is_mock: false` only when both calls succeed with non-boolean `int` counts and no GraphQL `errors`. Any failure returns the complete `40` / `370` fixture with `is_mock: true` atomically — never mixing live repos with fixture commits (or vice versa) and never serving stale last-good overview payloads.
   - Both live and fallback `GitHubOverviewResponse` objects are cached directly under `overview_{username}` for `CACHE_TTL_SECONDS`. Never reintroduce `OverviewState`, `BackgroundTasks`, `refresh_commits`, `compute_total_commits`, `/user/repos` counts, or `commits_total_*` keys.
3. **Owned public project list (Projects section)**:
   - `project_service.py` fetches `/user/repos?affiliation=owner&visibility=all` for catalog purposes only, filters to public non-fork non-archived repos owned by `GITHUB_USERNAME`, and returns the top 5 by stars then `pushed_at`. This `/user/repos` usage is for `/api/projects` — never use it for the About `Repositories` counter.
4. **Backend-only token**:
   - `GITHUB_TOKEN` is read by `app/core/config.py` from local `.env` or Render's dashboard. It is never referenced by `frontend/src` or emitted into `dist/`. The Vercel rewrite keeps all API traffic behind the FastAPI gateway.
5. **Project snapshot fallback**:
   - Live project lists are written atomically to `PROJECTS_SNAPSHOT_PATH` (`backend/data/projects_snapshot.json`, gitignored). Failures serve snapshot → committed `projects_fallback.json`, all cached under `projects_list` so a down GitHub is not hammered.
6. **Deterministic atomic sample fallback**:
   - Overview fallback constants are `40` repos / `370` commits in `github_overview_fallback.json`; the UI displays a small `* Displaying sample telemetry (fallback mode)` note whenever `is_mock: true`.
7. **Exact small counts and clean loading placeholders**:
   - The About stat bar renders `'—'` when `overviewData` or a metric field is nullish. Counts `< 10,000` render with `toLocaleString('en-US')` (e.g., `1,420`) and `>= 10,000` render as integer `k+` (e.g., `10k+`, `12k+`).
8. **Closeout decisions are locked, not implicit**:
   - Merge keeps `CACHE_TTL_SECONDS: "900"`, adopts main's Render deploy-hook safety check, keeps the branch's `working-directory: ./frontend` Vercel build, and keeps the `frontend/vercel.json` trailing newline.
   - Token rotation for telemetry uses a fine-grained PAT with **Public Repositories (read-only)** and **Metadata: read-only** (public profile + GraphQL contributions only; no all-repository or `Contents` scope required). No token is ever added to workflow files.
   - Live calendar booking is deferred beyond M2 by a signed-off amendment to `specs/constitution.md` plus the roadmap update; the CTA relabel is a logged future code task.

---

## 4. Verification & Test Evidence

### Current Verified Snapshot — 2026-12-28 (authoritative)
- **Backend:** `cd backend && uv run python -m pytest tests -q` → **69/69 PASSED**; `uv run python -m compileall app tests -q` clean.
- **Frontend:** `npm run lint`, `npm test -- --run` (**34/34 Vitest passed** across 6 files; `AboutSection.test.jsx` = 18 tests), `npm run build` all clean.
- **Live smoke (port `8001`, token from `backend/.env`):** `/api/health` → `200`, `/docs` → `200`; `GET /api/github/overview?username=myrson2` → `200`, `is_mock: false`, `total_repos: 45`, `total_commits: 407` (matches public `api.github.com/users/myrson2` `public_repos = 45`). Warm service cache read ~`0.01ms`.
- **Fallback smoke (`GITHUB_TOKEN=""`):** `GET /api/github/overview` → `200`, `total_repos: 40`, `total_commits: 370`, `is_mock: true`.
- **Browser check (headless Edge via CDP at `375px` and `1280px`):** 2 equal-width side-by-side panels (`Repositories`, `Commits`), single `1px` divider on panel 1, monospace counters, `About` label left column on desktop / stacked on mobile, `portfolio_overview_cache` populated in `localStorage`.
- **Secret audit:** 0 matches for `GITHUB_TOKEN`/`ghp_`/`github_pat_` across `frontend/` (excluding `node_modules`) and `frontend/dist`; `.env.example` placeholders empty.
- Full details recorded in `specs/feature/2026-11-25-about-two-panel-github-telemetry/validation.md`.

> The test counts, project routes, and `49`/`370` smoke results in the subsections below are **historical (2026-11-06 / 2026-11-19)** and retained for provenance only.

### Historical Backend Pytest Suite — 31/31 PASSED (2026-11-06)
Executed via `cd backend && .\.venv\Scripts\python.exe -m pytest -q`:
- `tests/test_projects.py`: curated list, eMSME detail, ColorGame detail, unknown-slug 404.
- `tests/test_github_live.py`: Link-header parsing (next + last page), owned-repo count (private repos via `GET /user/repos`), public-only fallback, non-owner guard, 2-page commit pagination (108 commits, fork skipped), upstream failure returns `None`, cached live overview, background deferral, background cache patch.
- `tests/test_github_overview.py`: fallback mode and cache stability.
- `tests/test_github_calendar.py`: fallback calendar shape.
- `tests/test_contact.py`, `tests/test_cors.py`, `tests/test_health.py`: unchanged and passing.

### Frontend Vitest Suite — 7 files / 21 tests PASSED
Executed via `cd frontend && npm test`:
- `ProjectDeepDiveModal.test.jsx`: 5 passed (eMSME render, architecture, challenges, sandbox, not-found).
- `ProjectsSection.test.jsx`: 2 passed (featured cards + two Case Study buttons).
- `AboutSection.test.jsx`: 3 passed (socials, formatted counters, exact sub-1,000 count).
- `ScheduleMeetingModal`, `CertificationsCarousel`, `GitHubCalendarGrid`, `ProfileHeader`: all passed.

### Production Build
Executed via `cd frontend && npm run build`:
```
✓ 1588 modules transformed.
dist/index.html                   0.87 kB │ gzip:  0.49 kB
dist/assets/index-3H1Amsas.css  248.89 kB │ gzip: 34.82 kB
dist/assets/index-D0Tl7wuW.js   200.17 kB │ gzip: 60.76 kB
✓ built in 8.45s
```

### Live GitHub & Endpoint Smoke Test
- Local token authenticated successfully: `GET /users/myrson2` → `200`, 40 public repos; authenticated `GET /user/repos?visibility=all` → **49 total repos** (9 private, 3 forks), rate limit remaining 4,991.
- `GitHubService.get_overview("myrson2")` → live `is_mock: false`, **49 repos**, **370 public non-fork commits**; first scan `7.15s`, cached second call `0.05ms`.
- `GET /api/github/overview` through `TestClient` → `200`, `is_mock: false`, 49 repos, 370 commits.
- `GET /api/projects` → only `eMSME` and `colorgame`, with live stars/forks/language metadata.
- `GET /api/projects/eMSME` → `200`, full detail with 4 metrics.
- `GET /api/projects/equiptrack` → `404 {"detail":"Project not found"}`.

### Secret Audit
- `grep` over `frontend/src` and `frontend/dist` for `GITHUB_TOKEN`, `RESEND_API_KEY`, `github_pat_`, `ghp_`, `gho_` → **0 matches**.
- `backend/.env.example` contains only empty placeholders.
- The real token remains in local `backend/.env` (git-ignored) and must be supplied through the Render dashboard in production.

### Documentation-Plane Verification (2026-11-19)

- Created the three closeout triad files, applied all option-(b) spec edits, and refreshed `README.md`.
- Confirmed no runtime source, CI config, or secret was changed; no code rebuild was required for the spec edits.
- Deployed Render/Vercel checks remain pending; see the checklist in §5.

---

## 5. Operational Runbook

### Local Backend
```powershell
cd backend
# backend/.env:
#   GITHUB_USERNAME=myrson2
#   GITHUB_TOKEN=<fine-grained PAT, public repositories read-only + Metadata: read-only>
#   CACHE_TTL_SECONDS=900
uv run uvicorn app.main:app --reload --port 8001
```
- Swagger: `http://localhost:8001/docs`
- Health: `http://localhost:8001/api/health`
- Overview: `http://localhost:8001/api/github/overview?username=myrson2`
- Calendar: `http://localhost:8001/api/github/calendar?username=myrson2`
- Projects: `http://localhost:8001/api/projects`
- Token scope: `total_repos` comes from `public_repos` and `total_commits` from GraphQL `totalCommitContributions` — **all-repository access and `Contents` scope are not needed**. A fine-grained PAT scoped to **Public Repositories (read-only)** + **Metadata: read-only** suffices. For `/api/projects` live top-repo listing the token must belong to `GITHUB_USERNAME` (public repo listing via `/user/repos` filters to public repos). The local `.env` can use `gh auth token` for verification.

### Local Frontend
```powershell
cd frontend
npm run dev
```
- App: `http://localhost:5173`

### Tests (Windows-safe, per `AGENTS.md` §4)
```powershell
cd backend
uv run python -m pytest tests -q

cd ..\frontend
npm run lint
npm test -- --run
npm run build
```

### Deployment Checklist
1. Use a fine-grained PAT with **Public Repositories (read-only)** and **Metadata: read-only** (public profile + GraphQL contributions; no all-repository or Contents scope needed for telemetry).
2. In the Render dashboard, set `GITHUB_TOKEN` to the token value. Do **not** commit it to `render.yaml`, `.env.example`, or workflow files.
3. Confirm Render environment includes `GITHUB_USERNAME=myrson2`, `CACHE_TTL_SECONDS=900`, and the existing Resend variables. Redeploy the backend.
4. Redeploy the frontend so `frontend/vercel.json` applies the `/api/$1` rewrite.
5. Verify:
   ```bash
   curl https://personal-portfolio-c6mp.onrender.com/api/health
   curl "https://personal-portfolio-c6mp.onrender.com/api/github/overview?username=myrson2"
   # Live expected: is_mock: false, total_repos == public GitHub profile repo count; never hardcoded 49.
   curl "https://personal-portfolio-c6mp.onrender.com/api/github/calendar?username=myrson2"
   curl https://personal-portfolio-c6mp.onrender.com/api/projects
   curl "https://<vercel-domain>/api/github/overview?username=myrson2"          # identical through rewrite
   ```
6. Open the deployed site at 375px and 1200px+; confirm the About section shows exactly 2 panels (`Repositories`, `Commits`) side by side with `'—'` only while loading and the sample telemetry notice shown if and only if `is_mock: true`.

---

## 6. Known Limitations & Next Handoff

| Item | Disposition |
|---|---|
| Commits metric is rolling 365-day contributions, not all-time commits | Uses GraphQL `contributionsCollection.totalCommitContributions` (default rolling-year window); matches the constitution's Annual Commits definition. Never mix with lifetime totals. |
| Unset token always serves `40` / `370` sample telemetry | By design per ADR-0001; frontend surfaces the sample telemetry notice (`is_mock: true`) and prefers matching last-live `localStorage` data with `is_mock: true`. |
| Upstream failure discards partial overview data | Intentional atomic fallback (`40`/`370`) prevents mixing live and fixture halves and keeps HTTP `200`. |
| Render free-tier cold start (30–50s) | Accepted for M1. The frontend shows `'—'` / `localStorage` cached values and the backend returns fallbacks rather than errors. |
| GitHub rate limits | Token + 15-minute TTL + only 2 upstream calls per cold overview miss keep usage low. `401/403/429` always degrade to cached/fixture data (`200`, never `500`). |
| Deployment is not yet live-verified | Complete the Render/Vercel redeploy checklist above, then flip the deployed acceptance boxes in `validation.md`. |
| Milestone 2 closeout plan is recorded but not executed | Merge, token rotation, redeploy, and live checks remain user-executed steps; tracked in `FEAT-M2-CLOSEOUT-RELEASE`. |

**Next roadmap item:** Milestone 3 — AI Engineer Showcase Sandbox, per [`specs/roadmap.md`](file:///C:/Users/merss/Personal-Portfolio/specs/roadmap.md). Begin with a dedicated feature triad for the sandbox; keep the deferred meeting scheduler in the M2 Deferred Backlog unless M3 explicitly schedules it. Prerequisites: all M2 exit criteria met, `main` contains the merged closeout branch, live curl checks recorded, and Lighthouse ≥ 95 / WCAG 2.1 AA measurements captured here. **Never add `GITHUB_TOKEN` to workflow files** — the token belongs only in the Render dashboard.
