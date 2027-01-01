# API Design Report & System Flow Guide

> **Repository:** `Personal-Portfolio` (`myrson2/Personal-Portfolio`)
> **Report date:** 2026-12-28
> **Ground truth:** Verified directly against `backend/app/**`, `frontend/src/**`, `render.yaml`, `frontend/vite.config.js`, `frontend/vercel.json`, and `docs/adr/0001-github-overview-public-repos-and-annual-commits.md` (ADR-0001).
> **Verification on report date:** Backend `69/69` pytest passed (`uv run python -m pytest tests -q`); Frontend `34/34` Vitest passed (`npm test`).
> **Why this report exists:** Several older docs (`README.md` API table, parts of `specs/roadmap.md`, `backend/.env.example` comments) describe retired behavior. This report documents **what the code actually does today**, and flags documentation drift in [Section 6.3](#63-documentation-drift-vs-actual-code).

---

## Table of Contents

1. [What Kind of API Is This? (Big Picture)](#1-what-kind-of-api-is-this-big-picture)
2. [Architecture & Where Things Live](#2-architecture--where-things-live)
3. [Complete API Reference (Code-Verified)](#3-complete-api-reference-code-verified)
4. [Cross-Cutting API Design Patterns](#4-cross-cutting-api-design-patterns)
5. [Simple End-to-End System Flows](#5-simple-end-to-end-system-flows)
6. [Design Trade-offs, Failure Modes & Documentation Drift](#6-design-trade-offs-failure-modes--documentation-drift)
7. [How the API Is Tested](#7-how-the-api-is-tested)
8. [Quick-Reference Cheat Sheet](#8-quick-reference-cheat-sheet)

---

## 1. What Kind of API Is This? (Big Picture)

### Plain-English Mental Model: The Hotel Concierge Desk

Think of this backend as a **hotel concierge desk** between a guest (the React frontend) and outside services (GitHub and Resend email):

- **The guest never deals with outside companies directly.** The concierge holds all the private membership cards (`GITHUB_TOKEN`, `RESEND_API_KEY`) in a locked drawer. The guest never sees them.
- **The concierge keeps a short-term notebook (TTL cache).** If five guests ask for today's weather, the concierge calls the weather line once and reads from the notebook for the next 15–30 minutes.
- **The concierge never ruins your vacation over a supplier outage (read resilience).** If GitHub is offline or rate-limited, the concierge hands you a neat printed card labeled *"sample data"* (`is_mock: true`) with HTTP `200` — or last-known-good activity / saved project snapshots — instead of showing you an error screen.
- **When you ask them to mail a letter, they tell you the truth (write honesty).** Sending a contact message is an action, not decoration. If delivery fails (rate limit or Resend outage), the API returns a real error status (`429` or `503`) so the UI can warn you instead of pretending your message arrived.

### Technical Classification

| Property | Choice in This Repo | Meaning |
| :--- | :--- | :--- |
| **API Style** | **REST over JSON** (public surface) | Resource-oriented URLs, standard HTTP methods (`GET`, `POST`), JSON bodies, meaningful status codes on writes. |
| **Upstream Style (mixed)** | **GitHub REST + GitHub GraphQL** | REST (`GET /users/{username}`, `GET /user/repos`) for repo/profile lists; GraphQL (`POST /graphql`) for commit/calendar contribution aggregates. |
| **Architecture Role** | **Backend-as-Gateway / Caching Proxy** | FastAPI sits between React and third parties. React only ever calls relative `/api/*` URLs. |
| **Authentication Model** | **No end-user auth** | No login, JWT, sessions, or cookies. Public `GET` endpoints; public `POST` contact guarded by validation + IP rate limiting. |
| **Persistence Model** | **Stateless API + ephemeral cache** | No SQL/NoSQL database, no ORM. State lives in process RAM (`TTLCache`, last-good dict, rate-limit counters), one on-disk JSON snapshot, and browser `localStorage`. |
| **Contract Enforcement** | **Pydantic v2 request & response models** | FastAPI validates every body automatically (`422` on failure) and filters/validates outgoing JSON via `response_model`. |
| **Failure Philosophy** | **Reads degrade softly; writes fail explicitly** | Read endpoints return `200` with `is_mock: true` on upstream failure. Contact write returns `422`/`429`/`503` on failure (except explicit dev `mock` mode). |

### Why Not Let React Call GitHub Directly?

1. **Secret safety:** GitHub's contribution GraphQL API requires an `Authorization` token. Putting `GITHUB_TOKEN` in React bundles it into public JavaScript that anyone can read and abuse. Here, `GITHUB_TOKEN` is read only by Python (`backend/app/core/config.py`).
2. **Rate-limit protection:** Unauthenticated GitHub allows ~60 requests/hour per IP; even authenticated tokens get rate-limited under traffic. Backend TTL caching collapses repeated page loads into at most one upstream call per 15–30 minutes per username (targeting the mission KPI of ≥90% cache hit ratio in `specs/mission.md`).
3. **CORS & shape control:** The backend reshapes messy third-party payloads into tiny, stable frontend contracts (e.g., calendar levels mapped to integers `0–4`, projects reduced to exactly 4 fields).

---

## 2. Architecture & Where Things Live

### 2.1 High-Level System Topology

```text
+-----------------------------------------------------------------------------------+
|                              BROWSER (React 18 + Vite)                            |
|  Components: App, AboutSection, ProjectsSection, GitHubCalendarGrid,              |
|              ScheduleMeetingModal                                                 |
|       | All network calls go through ONE module: src/services/api.js              |
|       | fetch('/api/...')  <-- relative URL, same-origin from the browser's view  |
+---------------------------------------+-------------------------------------------+
                                        |
             +--------------------------+---------------------------+
             | LOCAL DEVELOPMENT        | PRODUCTION                |
             v                          v                           |
|  Vite Dev Server (:5173)   |  Vercel Static Hosting                |
|  vite.config.js proxy:     |  vercel.json rewrite:                 |
|  '/api' -> http://         |  /api/(.*) -> https://personal-       |
|  127.0.0.1:8001            |  portfolio-c6mp.onrender.com/api/$1   |
+------------+---------------+----------+----------------------------+
             |                          |
             +------------+-------------+
                          v
+-----------------------------------------------------------------------------------+
|                         FASTAPI BACKEND (Uvicorn)                                 |
|  Local: uv run uvicorn app.main:app --reload --port 8001                           |
|  Render: Docker container (python:3.12-slim) listening on port 8000                |
|                                                                                   |
|  main.py: CORSMiddleware -> include_router(api_router, prefix="/api")             |
|                                                                                   |
|  api/router.py                                                                    |
|   |-- endpoints/health.py    -> GET  /api/health                                  |
|   |-- endpoints/github.py    -> GET  /api/github/overview                         |
|   |                           GET  /api/github/calendar                           |
|   |-- endpoints/projects.py  -> GET  /api/projects                                |
|   '-- endpoints/contact.py   -> POST /api/contact/send                            |
|                                 POST /api/contact/placeholder (legacy)            |
|       |                                                                           |
|       v  (calls services; never calls GitHub/Resend directly except health stub)  |
|  services/                                                                        |
|   |-- github_service.py    -> overview (direct httpx + asyncio.gather)            |
|   |                           calendar (GitHubTransport -> post_graphql)          |
|   |-- project_service.py   -> /user/repos pagination + snapshot write/read        |
|   '-- email_service.py     -> Resend SDK via asyncio.to_thread                     |
|                                                                                   |
|  core/                                                                            |
|   |-- config.py          -> pydantic-settings (reads .env / env vars)             |
|   |-- cache.py           -> shared TTLCache(maxsize=100, ttl=CACHE_TTL_SECONDS)   |
|   |-- rate_limiter.py    -> IPRateLimiter (TTLCache maxsize=1000, ttl=900s)       |
|   '-- github_transport.py-> async httpx wrapper for GitHub REST & GraphQL         |
+----------+--------------------------+-------------------+--------------------------+
           |                          |                   |
           v                          v                   v
+---------------------+   +-------------------------+   +---------------------------+
| GitHub REST API     |   | GitHub GraphQL API      |   | Resend Email API          |
| api.github.com/...  |   | POST api.github.com/    |   | (via `resend` Python SDK) |
| /users/{username}   |   | graphql                 |   +---------------------------+
| /user/repos         |   | totalCommitContributions|
+---------------------+   | contributionCalendar    |
                          +-------------------------+

 Local disk fallbacks (inside backend/):
 - app/fixtures/github_overview_fallback.json   (40 repos / 370 commits, committed)
 - app/fixtures/github_calendar_fallback.json   (1,510 contributions, committed)
 - app/fixtures/projects_fallback.json          ([] empty list, committed)
 - data/projects_snapshot.json                  (last-known-good top-5, written at runtime)
```

### 2.2 Backend Request Lifecycle (Layered Design)

Every request travels through predictable layers. Keeping layers thin is why the codebase is easy to trace:

| Layer | Files | Responsibility | What it should NOT do |
| :--- | :--- | :--- | :--- |
| **App Entry & Middleware** | `backend/app/main.py` | Creates `FastAPI(...)`, attaches `CORSMiddleware`, mounts `api_router` under `/api`, exposes `GET /`. | Business logic or external calls. |
| **Router Aggregation** | `backend/app/api/router.py` | Imports the 4 sub-routers (`health`, `github`, `contact`, `projects`) and registers them on one `APIRouter`. | Validation rules. |
| **HTTP Endpoints** | `backend/app/api/endpoints/*.py` | Declare method/path/query/body types, `response_model`, status codes, tags; call rate limiter or service; return result. | Direct GitHub/Resend HTTP calls or cache-key logic. |
| **Contracts (Schemas)** | `backend/app/models/*.py` | Pydantic models for request validation and response serialization (`GitHubOverviewResponse`, `ContactSendRequest`, `ProjectsResponse`, etc.). | I/O or settings lookup. |
| **Services** | `backend/app/services/*.py` | Orchestrate upstream calls, apply filtering/sorting rules, check/populate cache, apply fallback policy. | HTTP response formatting (except raising `HTTPException` for write failures). |
| **Core Infrastructure** | `backend/app/core/*.py` | Settings (`config.py`), shared TTL cache (`cache.py`), IP rate limiter (`rate_limiter.py`), GitHub HTTP adapter (`github_transport.py`). | Knowing which UI component consumes the data. |

> **Layering nuance worth noticing:** In a textbook architecture, *all* GitHub HTTP calls would go through `core/github_transport.py`. In the actual code, **only `get_calendar()` uses `GitHubTransport`**. `get_overview()` and `project_service.py` call `httpx.AsyncClient` directly. ADR-0001 explicitly locks `get_overview()` to direct `httpx.AsyncClient(timeout=6.0)` + `asyncio.gather` and forbids refactoring it into transport/pagination helpers.

### 2.3 Why Mix GitHub REST and GraphQL Upstream?

GitHub exposes two different APIs, and this project uses each where it is cheapest:

- **REST (`https://api.github.com/...`)** — simple `GET` URLs returning JSON objects/lists. Great for `GET /users/{username}` (returns `public_repos`, `name`, `bio`, `avatar_url`, `followers`, etc.) and `GET /user/repos` (lists repositories with `stargazers_count`, `language`, `pushed_at`).
- **GraphQL (`https://api.github.com/graphql`)** — `POST` a query describing exactly the fields you want. Used for **contribution data** (`totalCommitContributions` and `contributionCalendar`) because GitHub REST has no single endpoint that gives "my rolling 365-day commit count" without paginating through every repository's commit history (which previously took ~7 seconds and caused rate limits — the exact problem ADR-0001 eliminated).
- **Resend (Email)** — accessed via the official `resend` Python SDK, not raw HTTP. Because the Resend SDK is synchronous (blocking), `email_service.py` runs it with `await asyncio.to_thread(resend.Emails.send, params)` so it doesn't freeze FastAPI's async event loop.

### 2.4 Local vs. Production Networking & Ports

| Environment | Frontend URL | Backend URL | How `/api` reaches backend | Why it matters |
| :--- | :--- | :--- | :--- | :--- |
| **Local dev** | `http://localhost:5173` | `http://127.0.0.1:8001` (convention) | Vite dev-server proxy in `frontend/vite.config.js` forwards `/api` → `http://127.0.0.1:8001` with `changeOrigin: true`. | Browser sees same-origin `:5173` (no CORS preflight). Target is IPv4 `127.0.0.1` on purpose: on Windows `localhost` can resolve to IPv6 `::1` first and miss Uvicorn bound to `127.0.0.1`. |
| **Production** | Vercel domain (e.g., `https://<app>.vercel.app`) | Render Docker web service: `https://personal-portfolio-c6mp.onrender.com` | `frontend/vercel.json` rewrite `/api/(.*)` → `https://personal-portfolio-c6mp.onrender.com/api/$1`. | Preserves the `/api` prefix. Browser still calls same-origin `/api/...`, so `GITHUB_TOKEN` and backend hostname handling stay server-side. |
| **Container / Render internal** | — | `0.0.0.0:8000` (`backend/Dockerfile` `CMD`) | Render routes external HTTPS traffic to container port `8000` and polls `healthCheckPath: /api/health` (`render.yaml`). | Port `8001` is only a **local** convention; `8000` is the container port (and locally `8000` may be occupied by PostgreSQL on the owner's machine). |
| **Direct cross-origin browser calls** | `http://localhost:5173` or `http://127.0.0.1:5173` | Direct backend URL | CORS middleware checks `Origin` against `settings.cors_origins`. | Defaults to `ALLOWED_ORIGINS="http://localhost:5173,http://127.0.0.1:5173"` in `config.py`. `render.yaml` does not override `ALLOWED_ORIGINS`, which is fine because production traffic arrives via Vercel's server-side rewrite rather than cross-origin browser CORS. |

---

## 3. Complete API Reference (Code-Verified)

### 3.0 Master Endpoint Table

| Method | Full Path | Auth | Success Status | Other Status Codes | Cached? | Rate Limited? | Used by Current UI? |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `GET` | `/` | None | `200` | — | No | No | No (human/browser entry info) |
| `GET` | `/api/health` | None | `200` | — | No | No | Indirectly (Render health probe) |
| `GET` | `/api/github/overview` | None | `200` (live or fallback) | `422` (invalid query type, rare) | Yes (`overview_{username}`) | No | Yes (`App.jsx` → `AboutSection`) |
| `GET` | `/api/github/calendar` | None | `200` (live or fallback) | `422` (rare) | Yes (`calendar_{username}`) | No | Yes (`App.jsx` → `GitHubCalendarGrid`) |
| `GET` | `/api/projects` | None | `200` (live, snapshot, or fixture) | `422` (rare) | Yes (`projects_list`) | No | Yes (`ProjectsSection`) |
| `POST` | `/api/contact/send` | None | `200` (`sent` or `mock`) | `422` (bad body), `429` (rate limit), `503` (Resend failure) | No | **Yes (3 / IP / 15 min)** | Yes (`ScheduleMeetingModal`) |
| `POST` | `/api/contact/placeholder` | None | `201` | `422` (bad body) | No | No | **No** (legacy M1 stub; still mounted & tested) |
| `GET` | `/docs`, `/redoc`, `/openapi.json` | None | `200` | — | No | No | Yes (developers / Swagger UI) |

> **Removed endpoint:** `GET /api/projects/{slug}` **no longer exists** and returns `404 Not Found`. It was removed in `FEAT-PROJECTS-OWNED-REPOS` (2026-11-25). Any doc listing it (including `README.md` line 181) is outdated.

---

### 3.1 `GET /` — Service Root Banner

- **Code:** `backend/app/main.py:24-30`
- **Purpose:** Human-friendly pointer to docs and health check (lives outside `/api`).
- **Response `200`:**

```json
{
  "message": "Jose Myrson O. Beros Portfolio API",
  "docs": "/docs",
  "health": "/api/health"
}
```

---

### 3.2 `GET /api/health` — Liveness Probe

- **Code:** `backend/app/api/endpoints/health.py`
- **Purpose:** Tells Render (and developers) the FastAPI process is up and able to serve requests. Does **not** check GitHub or Resend connectivity.
- **Parameters / Body:** None.
- **Response `200`:**

| Field | Type | Description |
| :--- | :--- | :--- |
| `status` | `string` | Always `"ok"`. |
| `service` | `string` | Always `"personal-portfolio-backend"`. |
| `timestamp` | `string` | Current UTC time in ISO-8601 format (e.g., `"2026-12-28T15:04:05.123456+00:00"`). |

```json
{
  "status": "ok",
  "service": "personal-portfolio-backend",
  "timestamp": "2026-12-28T15:04:05.123456+00:00"
}
```

---

### 3.3 `GET /api/github/overview` — Proof-of-Work Telemetry (Locked by ADR-0001)

- **Code path:**
  - Endpoint: `backend/app/api/endpoints/github.py:10-15`
  - Service: `backend/app/services/github_service.py:187-235` (`GitHubService.get_overview`)
  - Model: `backend/app/models/github.py:5-17` (`GitHubOverviewResponse`)
  - Fixture: `backend/app/fixtures/github_overview_fallback.json`
  - Frontend caller: `frontend/src/services/api.js:59-83` (`fetchGitHubOverview`) ← `App.jsx` → `AboutSection.jsx`
- **Governing spec / ADR:** `specs/feature/2026-11-25-about-two-panel-github-telemetry/` and `docs/adr/0001-github-overview-public-repos-and-annual-commits.md` (2026-12-28).

#### Request

| Input | Location | Type | Default | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `username` | Query parameter (`?username=...`) | `string` | `None` → falls back to `settings.GITHUB_USERNAME` (`"myrson2"`) | Frontend always passes `username=myrson2`. |

#### Response Model (`GitHubOverviewResponse`)

| Field | Type | Meaning |
| :--- | :--- | :--- |
| `username` | `string` | `user.login` from GitHub on live success, or requested username. |
| `name` | `string \| null` | Profile display name. |
| `bio` | `string \| null` | GitHub profile bio. |
| `avatar_url` | `string \| null` | Avatar image URL. |
| `html_url` | `string \| null` | GitHub profile URL (defaults to `https://github.com/{username}` if missing). |
| `total_repos` | `int` | **Public Repository Count**: strictly `public_repos` from `GET /users/{username}`. Never private repos. |
| `total_commits` | `int` | **Annual Commits**: strictly GraphQL `contributionsCollection.totalCommitContributions` (rolling 365 days). |
| `followers` | `int` | GitHub `followers` (coerced to `0` if not a non-boolean `int`). |
| `following` | `int` | GitHub `following` (coerced to `0` if not a non-boolean `int`). |
| `status` | `string` | `"Online"` (drives header `Online ●` indicator via `App.jsx`). |
| `is_mock` | `bool` | `false` **only** on fully verified live data; `true` for any fallback payload. |
| `cached_at` | `string` (ISO timestamp) | Timestamp when this response object was constructed (stays constant on cache hits). |

#### Example Live Response (`200`, `is_mock: false`)

```json
{
  "username": "myrson2",
  "name": "Jose Myrson O. Beros",
  "bio": "Full-stack engineer building AI systems and scalable web applications.",
  "avatar_url": "https://avatars.githubusercontent.com/u/120286897?v=4",
  "html_url": "https://github.com/myrson2",
  "total_repos": 45,
  "total_commits": 407,
  "followers": 18,
  "following": 24,
  "status": "Online",
  "is_mock": false,
  "cached_at": "2026-12-28T15:00:00.000000+00:00"
}
```

#### Example Backend Fallback Response (`200`, `is_mock: true`)

Returned **atomically** (all fixture values together — never half-live, half-fixture) when `GITHUB_TOKEN` is empty, either upstream call fails/returns non-200/GraphQL `errors`, times out (>6s), or counts are missing/not integers (booleans are rejected too):

```json
{
  "username": "myrson2",
  "name": "Jose Myrson O. Beros",
  "bio": "Full-stack engineer building AI systems and scalable web applications.",
  "avatar_url": "https://avatars.githubusercontent.com/u/120286897?v=4",
  "html_url": "https://github.com/myrson2",
  "total_repos": 40,
  "total_commits": 370,
  "followers": 18,
  "following": 24,
  "status": "Online",
  "is_mock": true,
  "cached_at": "2026-12-28T15:00:03.000000+00:00"
}
```

#### Hard Invariants (Do Not Regress)

- **Always HTTP `200`** for upstream failures; clients detect fallback via `is_mock: true`.
- Cache stores the **`GitHubOverviewResponse` object directly** under key `overview_{username}` (live or fallback) — no wrapper state class, no background refresh.
- **Never** use `/user/repos` for this counter, `OverviewState`, `BackgroundTasks`, commit pagination scans, `commits_total_*` cache keys, a `49` fallback, or last-good stale overview substitution. (Why? The public portfolio counter must match the public GitHub profile's repository count, and serving stale commits labeled with a fresh timestamp hid staleness.)

---

### 3.4 `GET /api/github/calendar` — Contribution Heat Map

- **Code path:**
  - Endpoint: `backend/app/api/endpoints/github.py:18-23`
  - Service: `backend/app/services/github_service.py:237-289` (`get_calendar`)
  - Transport: `backend/app/core/github_transport.py` (`GitHubTransport.post_graphql`)
  - Models: `GitHubCalendarResponse`, `CalendarWeek`, `CalendarDay` in `backend/app/models/github.py`
  - Frontend caller: `frontend/src/services/api.js:103-120` (`fetchGitHubCalendar`) ← `App.jsx` → `GitHubCalendarGrid.jsx`

#### Request

| Input | Location | Type | Default |
| :--- | :--- | :--- | :--- |
| `username` | Query parameter | `string` | `settings.GITHUB_USERNAME` (`"myrson2"`) |

#### Upstream GraphQL Query (`CALENDAR_QUERY`)

Requests `user(login: $login).contributionsCollection.contributionCalendar` with `totalContributions` and `weeks { contributionDays { date contributionCount contributionLevel } }`.

GitHub's string enum levels are converted to numeric heat-map levels:

| GitHub `contributionLevel` | Numeric `level` |
| :--- | :--- |
| `NONE` (or unknown string) | `0` |
| `FIRST_QUARTILE` | `1` |
| `SECOND_QUARTILE` | `2` |
| `THIRD_QUARTILE` | `3` |
| `FOURTH_QUARTILE` | `4` |

#### Response Model (`GitHubCalendarResponse`)

| Field | Type | Description |
| :--- | :--- | :--- |
| `username` | `string` | Requested GitHub username. |
| `total_contributions` | `int` | Total contributions in the last year (fixture default: `1510`). |
| `weeks` | `CalendarWeek[]` | List of `{ "days": [ { "date": "YYYY-MM-DD", "count": int, "level": 0..4 } ] }`. |
| `is_mock` | `bool` | `false` when live GraphQL succeeded; `true` for last-good copies and fixtures. |
| `cached_at` | `string \| null` | ISO timestamp of response construction. |

#### Fallback Chain (3 Backend Tiers + Client Safety Net)

1. **Live GraphQL success** → build response (`is_mock: false`), store in `calendar_{username}` TTL cache **and** remember in `self._last_good_calendar[username]` (in-memory dict capped at 32 usernames, oldest evicted).
2. **Failure with remembered live data for this username** → return a `.model_copy()` of last-good data with `is_mock=True` and refreshed `cached_at` (original stored copy is not mutated). Cached under `calendar_{username}`.
3. **No remembered data** (e.g., fresh process with no token or immediate outage) → `github_calendar_fallback.json` (`total_contributions: 1510`, `is_mock: true`). Cached under `calendar_{username}`.
4. **Backend unreachable / non-200** → frontend `fetchGitHubCalendar` catches it and generates a deterministic 52-week grid (`generateFallbackWeeks()`, `total_contributions: 1510`, `is_mock: true`) in JavaScript.
5. **UI rendering:** `GitHubCalendarGrid` shows a `"Sample Activity"` badge whenever `is_mock` is true; while loading it shows `"Loading contribution heat map..."`. CSS classes `level-0` … `level-4` color each square.

---

### 3.5 `GET /api/projects` — Top Owned Public Repositories

- **Code path:**
  - Endpoint: `backend/app/api/endpoints/projects.py` (router prefix `/projects`)
  - Service: `backend/app/services/project_service.py`
  - Models: `backend/app/models/project.py` (`ProjectItem`, `ProjectsResponse` — both `ConfigDict(extra="forbid")`)
  - Snapshot on disk: `backend/data/projects_snapshot.json` (configurable via `PROJECTS_SNAPSHOT_PATH`)
  - Committed fixture: `backend/app/fixtures/projects_fallback.json` (currently `[]`)
  - Frontend caller: `frontend/src/services/api.js:199-254` (`fetchProjects`) ← `ProjectsSection.jsx` (calls `fetchProjects()` inside its own `useEffect`)

#### Request

No query parameters or body. Which GitHub account is queried is controlled **only** by server config (`settings.GITHUB_USERNAME`, default `myrson2`) and `settings.GITHUB_TOKEN`. (Unlike `/api/github/*`, there is no `?username=` override here.)

#### Response Model (`ProjectsResponse`)

| Field | Type | Values / Meaning |
| :--- | :--- | :--- |
| `projects` | `ProjectItem[]` | Up to **5** items, each `{ name: string, language: string \| null, description: string \| null, html_url: string }`. Extra fields are forbidden by schema. |
| `is_mock` | `bool` | `false` for live GitHub; `true` for snapshot or fixture. |
| `source` | `"live" \| "snapshot" \| "fixture"` | Backend provenance label telling you *where* the list came from. |
| `cached_at` | `string` | ISO timestamp. |

> **Frontend adds two more `source` values:** `api.js` can return `source: 'local_cache'` (from browser `localStorage`) or `source: 'offline'` (empty list when everything failed). Those never come from the backend itself.

#### Selection & Fallback Pipeline

1. Check backend TTL cache key `projects_list`. Hit → return immediately.
2. If `GITHUB_TOKEN` is set: open `httpx.AsyncClient(timeout=5.0)` and fetch `GET /user/repos` with `affiliation=owner, visibility=all, per_page=100, page=1..10` (stops early when a page has `< 100` items; aborts to `None` on any non-200 or non-list body).
3. Filter in Python (`select_projects`): `owner.login` matches `settings.GITHUB_USERNAME` (case-insensitive), **not private**, **not fork**, **not archived**, has `name` and `html_url`.
4. Sort by `pushed_at` descending, then stable-sort by `stargazers_count` descending (so ties in stars are broken by most recently pushed). Take top **5**.
5. Map to the 4-field `ProjectItem` (`language` stays `null` if GitHub reports none — never guessed).
6. **Atomically persist snapshot** to disk: write `projects_snapshot.json.tmp` then `os.replace(...)` (so a crash mid-write never corrupts the snapshot file).
7. Return `is_mock: false, source: "live"`.
8. **If anything above fails or token is missing:** read `data/projects_snapshot.json` → if valid, return `is_mock: true, source: "snapshot"`.
9. **If snapshot missing/corrupt:** read `app/fixtures/projects_fallback.json` (`[]`) → return `is_mock: true, source: "fixture"`.
10. **Both live and fallback responses are cached** under `projects_list` for `CACHE_TTL_SECONDS`.
11. **Frontend layer (`fetchProjects`):**
    - Non-empty `projects` from backend → save array to `localStorage` (`portfolio_projects_cache`) and display it.
    - Backend returns empty `projects` (cold-start `fixture`) or throws/non-200 → try `localStorage` cache (`source: 'local_cache'`, `is_mock: true`).
    - Still nothing → return `{ projects: [], is_mock: true, source: 'offline' }`; UI renders skeleton while loading, then `"No repositories currently available to display."` (never invents fake projects).

> **Why `/user/repos` is allowed here but banned in `/api/github/overview`:**
> `/api/projects` builds a *catalog of repositories* and explicitly filters `not r.get("private")` in Python before anything reaches the UI, and requests `affiliation=owner` so it can rank the owner's own projects. `/api/github/overview` computes a *public headline counter* that must match the number on the public GitHub profile (`public_repos`), and counting all-visibility owned repos (`49`) exposed a mismatch with public reality. Same upstream endpoint, two different domain meanings — see `GLOSSARY.md`.

---

### 3.6 `POST /api/contact/send` — Live Contact / Meeting Request (M2)

- **Code path:**
  - Endpoint: `backend/app/api/endpoints/contact.py:16-24`
  - Rate limiter: `backend/app/core/rate_limiter.py` (`rate_limiter = IPRateLimiter(max_calls=3)`)
  - Service: `backend/app/services/email_service.py` (`EmailService.send`)
  - Models: `ContactSendRequest`, `ContactSendResponse` in `backend/app/models/contact.py`
  - Frontend caller: `frontend/src/services/api.js:139-175` (`sendContact`) ← `ScheduleMeetingModal.jsx`

#### Request Body (`ContactSendRequest`)

| Field | Type | Required | Constraints |
| :--- | :--- | :--- | :--- |
| `name` | `string` | Yes | `min_length=1`, `max_length=100` |
| `email` | `string` | Yes | `min_length=3`, `max_length=255`, must match regex `^[\w\.-]+@[\w\.-]+\.\w+$`; validator strips whitespace and lowercases it. |
| `preferred_date` | `string \| null` | No | Default `null`, `max_length=50` (frontend sends `"YYYY-MM-DD"` or `null`). |
| `notes` | `string \| null` | No | Default `null`, `max_length=2000`. |

#### Response Model & Status Codes

| HTTP Status | Response Shape | When It Happens |
| :--- | :--- | :--- |
| `200 OK` | `{"status": "sent", "message": "Email delivered successfully"}` | `RESEND_API_KEY` set and `resend.Emails.send(...)` succeeded. |
| `200 OK` | `{"status": "mock", "message": "Email delivery skipped (no API key configured)"}` | `RESEND_API_KEY` is empty/unset. Deliberate local-dev fallback (no real email sent). |
| `422 Unprocessable Entity` | `{"detail": [{"type": ..., "loc": ["body", "email"], "msg": ..., "input": ...}]}` | Pydantic validation failed (bad email syntax, missing `name`, `notes` > 2000 chars, etc.). Happens **before** endpoint code or rate limiter runs. |
| `429 Too Many Requests` | `{"detail": "Too many requests. Please wait before submitting again."}` | 4th (or later) request from same client IP inside the 15-minute rate window. |
| `503 Service Unavailable` | `{"detail": "Delivery failed. Please try again."}` | `RESEND_API_KEY` is set, but Resend SDK raised an exception. |

`ContactSendResponse.status` is typed as `Literal["sent", "mock", "error"]` (note: `"error"` is part of the model's allowed values, though the service raises HTTP `503` instead of returning it in a body, and the frontend itself synthesizes `status: "error"` and `status: "rateLimit"` objects for the modal).

#### Frontend Result Normalization (`sendContact` in `api.js`)

`sendContact` **never throws** to the modal — it catches everything and returns a uniform object:

| Situation | Object returned to `ScheduleMeetingModal` | Modal `uiState` & UI effect |
| :--- | :--- | :--- |
| `res.status === 'sent'` or `'mock'` | `{ status: "sent" \| "mock", message }` | `'success'` → green success box, form resets & modal auto-closes after 3 seconds. |
| HTTP `429` | `{ status: "rateLimit", message: "Too many requests..." }` | `'rateLimit'` → amber warning alert with clock icon. |
| Other `!res.ok` (422, 503, etc.) | `{ status: "error", message }` (extracts `errorData.detail?.[0]?.msg \|\| errorData.detail` or fallback text) | `'error'` → red alert with clickable `mailto:contact@joseberos.dev` link. |
| Network exception (`fetch` throws) | `{ status: "error", message: "Failed to send..." }` | `'error'` → same red alert + direct email fallback. |

#### Email Delivery Details

- Runs `await asyncio.to_thread(resend.Emails.send, params)` — offloads blocking SDK network call to a thread pool.
- Sender is fixed: `"Portfolio <onboarding@resend.dev>"` (Resend's test onboarding domain).
- Recipient is `settings.RESEND_TO_EMAIL` if set, otherwise Resend's test address `"delivered@resend.dev"`.
- Subject: `f"Portfolio Contact: Meeting Request from {request.name}"`.
- Body: monospace-styled HTML containing `name`, `email`, `preferred_date`, and `notes`.
- Test `test_api_key_not_in_response` verifies `RESEND_API_KEY` never appears in HTTP responses.

---

### 3.7 `POST /api/contact/placeholder` — Legacy M1 Stub (Still Mounted)

- **Code:** `backend/app/api/endpoints/contact.py:27-38`
- **Status:** Still registered and tested (`test_contact_placeholder_valid_submission`), and `postContactPlaceholder()` still exists in `frontend/src/services/api.js:122-137`, **but no React component imports or calls it today**. `ScheduleMeetingModal` uses `sendContact` (`/api/contact/send`) instead.
- **Request (`ContactPlaceholderRequest`):**

| Field | Constraint | Default |
| :--- | :--- | :--- |
| `name` | `min_length=2`, `max_length=100` | required |
| `email` | `min_length=5`, `max_length=255`, regex check + strip/lowercase | required |
| `preferred_date` | optional string | `null` |
| `notes` | optional string, `max_length=1000` | `null` |
| `type` | string matching regex `^(meeting\|general\|community)$` | `"meeting"` |

- **Behavior:** No rate limiting, no email, no database write. Immediately returns **HTTP `201 Created`**:

```json
{
  "status": "success",
  "message": "Thank you, Jane Doe! Your request has been recorded. Full email delivery activates in Milestone 2.",
  "received_at": "2026-12-28T15:10:00.000000+00:00"
}
```

(The message text saying *"Full email delivery activates in Milestone 2"* is historical wording from M1 — M2 is already implemented via `/api/contact/send`.)

---

## 4. Cross-Cutting API Design Patterns

### 4.1 Configuration & Secret Management (`backend/app/core/config.py`)

Settings are loaded once into a singleton `settings = Settings()` using `pydantic-settings` (`BaseSettings`), reading environment variables and optionally a local `.env` file (`extra="ignore"`).

| Env Variable | Default (`config.py`) | Production / Render (`render.yaml`) | Purpose |
| :--- | :--- | :--- | :--- |
| `ENVIRONMENT` | `"development"` | unset (default) | Environment label. |
| `PORT` | `8001` | unset (Docker `CMD` hardcodes `--port 8000`) | Informational port setting; Dockerfile/Uvicorn CLI actually decides bind port. |
| `ALLOWED_ORIGINS` | `"http://localhost:5173,http://127.0.0.1:5173"` | unset (default used) | Comma-separated string split & stripped into `settings.cors_origins` list. |
| `GITHUB_USERNAME` | `"myrson2"` | `"myrson2"` | Default GitHub login for telemetry and projects owner filtering. |
| `GITHUB_TOKEN` | `""` (empty → forces mock mode) | `sync: false` (set in Render dashboard secret) | Bearer token attached as `Authorization: Bearer <token>` on server-side GitHub calls only. |
| `CACHE_TTL_SECONDS` | `1800` (30 min) | `"900"` (15 min) | Lifetime of entries in the shared backend `TTLCache`. |
| `PROJECTS_SNAPSHOT_PATH` | `"data/projects_snapshot.json"` | unset (default; relative to `backend/`) | Last-known-good projects snapshot file location. |
| `RESEND_API_KEY` | `""` (empty → `status: "mock"`) | `sync: false` (Render dashboard secret) | Authenticates Resend email sending. |
| `RESEND_TO_EMAIL` | `""` (falls back to `"delivered@resend.dev"`) | unset in `render.yaml` | Destination inbox for contact emails. |

> **Container secret hygiene:** `backend/.dockerignore` excludes `.env*` from the Docker build context so local `.env` secrets are never copied into the Render image. Secrets enter production only through Render's environment dashboard.

### 4.2 Multi-Layer Caching Architecture

There are **four distinct places** data is remembered, each with different rules. Confusing them is the #1 source of misunderstanding this system.

| Layer | Where it lives | Key / Location | What gets stored | Expiry / Eviction |
| :--- | :--- | :--- | :--- | :--- |
| **L1: Browser `localStorage`** | Visitor's browser | `portfolio_overview_cache`, `portfolio_projects_cache` | Overview: **only** responses with `is_mock === false` (saved without `is_mock` field; re-tagged `is_mock: true` when served from cache). Projects: only non-empty `projects` arrays. Calendar: **not cached** here. | **No time-based TTL!** Survives browser restarts until overwritten or manually cleared. All reads/writes wrapped in `try/catch` (private-mode/quota safe). |
| **L2: Backend Shared `TTLCache`** | FastAPI process RAM (`backend/app/core/cache.py`) | `overview_{username}`, `calendar_{username}`, `projects_list` | Full validated Pydantic response objects — **including fallback/mock responses**. `maxsize=100`. | `ttl = settings.CACHE_TTL_SECONDS` (default `1800s` / 30 min locally; `900s` / 15 min on Render). Lost on server restart; per-process (not shared across multiple Uvicorn workers). |
| **L3a: In-Memory Last-Good Store** | `GitHubService` instance RAM (`_last_good_calendar`) | `username` string | Only **live** `GitHubCalendarResponse` objects. **Overview never uses this.** Projects do not use this. | Not time-based; FIFO-capped at `MAX_REMEMBERED_USERS = 32` usernames. Survives TTL cache expiry (so a stale live calendar can be served as `is_mock: true` hours after cache expiry!). |
| **L3b: On-Disk Snapshot File** | Server filesystem (`backend/data/projects_snapshot.json`) | File path | Top-5 `ProjectItem` list written after a successful live projects fetch (`os.replace` atomic write). | Never expires on disk (survives backend restarts); replaced on each successful live fetch. |

And at the very bottom sit **static committed fixtures** (`backend/app/fixtures/*.json`) plus **frontend hardcoded fallbacks** (`40`/`370` overview and generated 52-week calendar in `api.js`) which require zero network or disk access.

#### Key Insight: Fallback Responses Are Cached Too

Look at `github_service.py:194-196` and `project_service.py:132-133`:

```python
# Even when GitHub fails and we serve the fixture, we cache it!
set_cached(cache_key, fallback)
```

**Why?** To protect a struggling or rate-limited GitHub API from being hammered on every visitor's page load.
**Trade-off:** If GitHub has a 2-second hiccup right as your cache expires, the fallback fixture gets cached for the **full 15–30 minutes**. For up to 15–30 minutes after GitHub recovers, visitors still see `is_mock: true` until that cache entry expires (or the server restarts / cache is cleared).

### 4.3 Resilience & Fallback Strategy Matrix

| Endpoint | On Upstream Failure | Serves Last-Good Live Data? | Mixes Live + Mock Fields? | HTTP Status on Upstream Failure | Signal to Frontend |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `/api/github/overview` | Whole fixture `40` / `370` (`github_overview_fallback.json`) | **No** (explicitly forbidden by ADR-0001) | **Never** (atomic all-or-nothing) | `200` | `is_mock: true` → frontend prefers its own last-live `localStorage` copy (`is_mock: true`) if username matches, else `40`/`370`, and shows *"* Displaying sample telemetry (fallback mode)"* note. |
| `/api/github/calendar` | Last-good in-memory calendar → JSON fixture (`1510`) → client-generated 52-week grid (`1510`) | **Yes** (re-tagged `is_mock: true`) | No (whole payload is either last-good or fixture) | `200` | `is_mock: true` → `"Sample Activity"` badge. |
| `/api/projects` | Disk snapshot → committed `[]` fixture → frontend `localStorage` → `[]` offline | **Yes** (`source: "snapshot"` on backend, `source: "local_cache"` on frontend) | No (whole list from one source) | `200` | `is_mock: true` + `source` enum tells provenance. |
| `/api/contact/send` | Explicit `mock` body **only** if `RESEND_API_KEY` unset. Actual delivery errors return `503`. | N/A (no cache) | N/A | `429` / `503` (or `422` for bad input) | Frontend maps to `rateLimit` / `error` UI states with direct email link. |

**Why the difference between Overview (never last-good) and Calendar (uses last-good)?**
- **Overview** counters (`45` repos, `407` commits) look exact and authoritative; serving old numbers with a fresh `cached_at` timestamp was misleading, and mixing live repos with fixture commits produced incoherent stats. ADR-0001 therefore mandates **atomic** fixture fallback (`40`/`370` together) and lets the browser's explicitly-marked `is_mock: true` cache handle nicer UX on repeat visits.
- **Calendar** is a visual texture/heat map where approximate recent activity is visually fine as long as it is clearly badged `"Sample Activity"` (`is_mock: true`).

### 4.4 Input Validation, Output Contracts & Python Gotchas

1. **Pydantic `response_model` acts as an output firewall.** Even if a service accidentally returns extra keys or wrong types, FastAPI validates and serializes strictly against `response_model` before sending JSON. `ProjectItem` and `ProjectsResponse` go further with `ConfigDict(extra="forbid")`.
2. **Python's `bool` is a subclass of `int`.** In Python, `isinstance(True, int)` is `True`! If GitHub ever returned `true` for a count, naive validation would accept `True` as `1`. `github_service.py` uses `_is_valid_count(value)`:
   ```python
   return isinstance(value, int) and not isinstance(value, bool)
   ```
3. **Email normalization at the boundary.** Both contact request models strip whitespace and lowercase `email` in `@field_validator("email")` before services ever see it.
4. **Consistent FastAPI error shape — and its two forms of `detail`:**
   - Validation errors (`422`) return `detail` as a **list of objects**: `{"detail": [{"msg": "...", "loc": ["body", "name"], ...}]}`.
   - Raised `HTTPException`s (`429`, `503`) return `detail` as a **string**: `{"detail": "Too many requests..."}`.
   - The frontend handles both: `errorData.detail?.[0]?.msg || errorData.detail || 'fallback message'`.

### 4.5 Rate Limiting (`backend/app/core/rate_limiter.py`)

- Only applied to `POST /api/contact/send` (contact/placeholder is not rate-limited).
- Storage: module-level `_rate_cache = TTLCache(maxsize=1000, ttl=900)` (15 minutes, up to 1,000 tracked IPs).
- Key: `request.client.host` (the TCP peer IP address as seen by Uvicorn).
- Algorithm: read `count = _rate_cache.get(ip, 0)` → if `count >= 3`, raise `HTTPException(429)` → else store `count + 1`.
- **Three subtle behaviors to understand:**
  1. **Runs after body validation, before email sending.** A malformed email returns `422` and does *not* use up quota. A valid body that fails at Resend (`503`) **does** use up quota because `rate_limiter.check(request)` runs before `email_service.send(...)`.
  2. **Every counted attempt refreshes that IP's 15-minute timer.** `cachetools.TTLCache.__setitem__` resets the expiry time of that key to `now + 900s`. So an IP making 1 request every 14 minutes will eventually hit 3 and get `429` until it pauses for a full 15 minutes.
  3. **In-memory & proxy-dependent.** Restarting the backend resets all counters. Also, the custom code does not parse `X-Forwarded-For` itself — it trusts whatever `request.client.host` Uvicorn resolved (Uvicorn's `--proxy-headers` behavior and Render's proxy determine whether this is the visitor's real IP or a proxy IP).

### 4.6 Concurrency & Timeouts

FastAPI runs on an async event loop: many requests can be *in flight* concurrently on one thread, as long as I/O `await`s instead of blocking.

| Flow | HTTP Client & Timeout | Concurrency Pattern | Worst-Case Cold Latency Budget |
| :--- | :--- | :--- | :--- |
| **Overview** | `httpx.AsyncClient(timeout=6.0)` shared by both calls | `asyncio.gather(_fetch_user(...), _fetch_annual_commits(...))` runs REST + GraphQL **simultaneously** | Bounded by ~6.0s total timeout (live smoke typically ~1.5–2.4s per `specs/context.md`). |
| **Calendar** | `GitHubTransport` creates `httpx.AsyncClient(timeout=5.0)`; `post_graphql` passes per-request `timeout=6.0` | Single `POST /graphql` | Up to 6.0s for GraphQL call. |
| **Projects** | `httpx.AsyncClient(timeout=5.0)` | Sequential `for page in range(1, 11)` loop over `/user/repos` pages | Up to 10 pages × 5s worst case (~50s if each page hangs — though real responses usually stop after page 1 because `< 100` repos per page). |
| **Contact Send** | Resend Python SDK (sync) via `asyncio.to_thread` | Runs in a worker thread so event loop stays free | Depends on Resend SDK/network (no explicit short timeout wrapper in `email_service.py`). |

### 4.7 Security Model Summary

- **Zero client secrets:** `GITHUB_TOKEN` and `RESEND_API_KEY` exist only in Python `settings` and `Authorization` headers sent from the backend. No `VITE_*` secret variables exist. Frontend builds (`dist/`) contain only relative `/api` URLs.
- **Strict CORS (`main.py`):** `allow_origins=settings.cors_origins` (explicit list, never `"*"`), `allow_methods=["GET", "POST", "OPTIONS"]`, `allow_headers=["*"]`, `allow_credentials=True`. (Browsers never send cookies here anyway since no auth cookies exist.)
- **Abuse controls on writes:** strict string length caps, regex email check, Pydantic type checks, and per-IP `3 / 15 min` rate limit on `/api/contact/send`.
- **Deliberate public surface:** `GET /api/github/*` accepts arbitrary `?username=` strings. This means anyone can query other users' public GitHub stats through your backend and consume your GitHub token's rate limit on cache misses (bounded by `TTLCache(maxsize=100)` for distinct usernames at a time). It's a harmless-for-M1/M2 convenience, but worth knowing it is an open proxy for public GitHub profile lookups.

---

## 5. Simple End-to-End System Flows

### 5.0 The 30-Second Overview

When a visitor opens your portfolio:

1. React mounts `App.jsx`. Two things fire immediately in parallel (`Promise.all`):
   - `fetchGitHubOverview('myrson2')` → `GET /api/github/overview?username=myrson2`
   - `fetchGitHubCalendar('myrson2')` → `GET /api/github/calendar?username=myrson2`
2. Simultaneously, `<ProjectsSection />` mounts and runs its own `useEffect`:
   - `fetchProjects()` → `GET /api/projects`
3. `<CertificationsCarousel />` needs **no API** — its content is local/static.
4. Every API call goes to relative `/api/...`, gets forwarded to FastAPI (by Vite locally or Vercel rewrite in prod), checks FastAPI's in-memory cache, and only talks to GitHub if the cache is cold and a `GITHUB_TOKEN` exists.
5. When a recruiter clicks **Schedule meeting** and submits the form, React calls `POST /api/contact/send`, which checks Pydantic rules → IP rate limit → sends email through Resend (or returns `mock` if no key) and updates the modal alert.

### 5.1 Flow 1 — About Stat Bar (`GET /api/github/overview`)

```mermaid
sequenceDiagram
    autonumber
    participant U as Browser (AboutSection)
    participant F as api.js (fetchGitHubOverview)
    participant B as FastAPI (github.py)
    participant S as GitHubService.get_overview
    participant C as TTLCache (RAM)
    participant G as GitHub REST + GraphQL

    U->>F: mount -> fetchGitHubOverview('myrson2')
    Note over U: overviewData = null -> renders '—' for both counters
    F->>B: GET /api/github/overview?username=myrson2
    B->>S: get_overview('myrson2')
    S->>C: get('overview_myrson2')
    alt Cache HIT
        C-->>S: cached GitHubOverviewResponse
        S-->>B: cached object (0 upstream calls)
    else Cache MISS
        alt No GITHUB_TOKEN configured
            S->>S: load github_overview_fallback.json (40 / 370, is_mock=True)
            S->>C: set('overview_myrson2', fallback)
            S-->>B: fallback
        else GITHUB_TOKEN set
            par Concurrent upstream calls (httpx.AsyncClient timeout=6.0)
                S->>G: GET /users/myrson2 (public_repos)
                S->>G: POST /graphql (totalCommitContributions)
            end
            alt Both succeed + valid non-bool ints + no GraphQL errors
                S->>S: build GitHubOverviewResponse(is_mock=False)
            else Any failure / timeout / bad payload
                S->>S: _load_fallback_overview() -> 40 / 370 atomic fixture
            end
            S->>C: set('overview_myrson2', response)
            S-->>B: response (HTTP 200)
        end
    end
    B-->>F: JSON (HTTP 200)
    alt data.is_mock === false
        F->>F: save to localStorage portfolio_overview_cache
        F-->>U: live data (is_mock: false)
    else data.is_mock === true (or network/HTTP error)
        F->>F: read localStorage cache (must match username, case-insensitive)
        alt Matching localStorage cache exists
            F-->>U: {...cached, is_mock: true}
        else No cache
            F-->>U: static {total_repos: 40, total_commits: 370, is_mock: true}
        end
    end
    Note over U: formatStatCount: <10,000 -> toLocaleString, >=10,000 -> '40k+'<br/>If is_mock: show '* Displaying sample telemetry (fallback mode)'
```

#### Step-by-Step Summary

1. **Initial paint:** `App` state starts with `overviewData = null`. `AboutSection` shows `'—'` (em dash) via `formatStatCount(undefined)` — no fake number flash during loading.
2. **Parallel fetch:** `App.jsx` calls `fetchGitHubOverview('myrson2')` and `fetchGitHubCalendar('myrson2')` together with `Promise.all`.
3. **Proxy hop:** Browser requests `/api/github/overview?username=myrson2`. Vite (local) or Vercel (prod) forwards it to FastAPI.
4. **Thin endpoint:** `get_github_overview` resolves `target_user = username or settings.GITHUB_USERNAME` and calls `github_service.get_overview(target_user)`.
5. **Cache check:** `get_cached("overview_myrson2")`. If found, return immediately (often `< 1ms`, no GitHub call).
6. **Token gate:** No `GITHUB_TOKEN` → immediately load `github_overview_fallback.json`, overwrite `username` with requested name, set `is_mock=True` and fresh `cached_at`, validate with `GitHubOverviewResponse(**data)`, cache it, return `200`.
7. **Live fetch:** `async with httpx.AsyncClient(timeout=6.0) as client:` runs `asyncio.gather` on:
   - `GET https://api.github.com/users/{username}` → extracts `public_repos` (must be non-boolean `int`).
   - `POST https://api.github.com/graphql` with `ANNUAL_COMMITS_QUERY` → checks HTTP `200`, `body.get("errors")` is falsy, walks `data → user → contributionsCollection → totalCommitContributions` (must be non-boolean `int`).
8. **Atomic decision:** If *either* half failed (`user is None`, `annual_commits is None`, or invalid `public_repos`), throw away the successful half and return the full `40`/`370` fixture with `is_mock=True`. Never mix halves.
9. **Client decision:** Even if backend returns `40`/`370` mock, `api.js` checks browser `localStorage` first and serves the visitor's last *real* numbers tagged `is_mock: true` if available — only showing raw `40`/`370` to first-time/offline visitors with no cache.
10. **Display formatting:** `< 10,000` → comma-formatted (`1,420`); `>= 10,000` → `k+` (`10k+`, `12k+`). Fallback footnote appears only when `overviewData.is_mock` is true.

---

### 5.2 Flow 2 — Contribution Heat Map (`GET /api/github/calendar`)

```text
App.jsx (useEffect)
   |
   v
fetchGitHubCalendar('myrson2')  ──fetch('/api/github/calendar?username=myrson2')──►  FastAPI get_github_calendar
                                                                                        |
                                                                                        v
                                                                         GitHubService.get_calendar('myrson2')
                                                                                        |
                                                                ┌───────────────────────┴───────────────────────┐
                                                                v                                               v
                                                    Cache hit: calendar_{username}?                 Cache miss
                                                    return cached immediately                               |
                                                                                      ┌─────────────────────┼──────────────────────┐
                                                                                      v                     v                      v
                                                                             No GITHUB_TOKEN          Token present           Exception /
                                                                             load fixture JSON        POST GraphQL            bad response
                                                                             (1510, is_mock=True)     CALENDAR_QUERY          (timeout/HTTP!=200/
                                                                                      |               (via GitHubTransport,    null user/etc.)
                                                                                      |                timeout=6.0s)                  |
                                                                                      |                     |                            |
                                                                                      |            valid cal_data?                         |
                                                                                      |            ├─ Yes: map weeks/days                   |
                                                                                      |            │   level string -> 0..4               |
                                                                                      |            │   is_mock=False                      |
                                                                                      |            │   cache + save to                   |
                                                                                      |            │   _last_good_calendar (max 32)       |
                                                                                      |            └─ No: fall through to fallback <───────┘
                                                                                      v
                                                                         Fallback selection:
                                                                         1. _last_good_calendar[username] exists?
                                                                            → model_copy(update={is_mock: True, cached_at: now})
                                                                         2. Else load github_calendar_fallback.json (1510, is_mock: True)
                                                                         3. Cache result under calendar_{username}
                                                                                        |
                                                                                        v
                                                                          HTTP 200 JSON ──► api.js
                                                                                        │
                                                          ┌─────────────────────────────┴──────────────────────────┐
                                                          v                                                        v
                                                 res.ok === true                                         fetch threw or res.ok false
                                          return res.json() directly (live or backend mock)          return client-generated 52-week grid
                                                                                                       (total_contributions: 1510, is_mock: true)
                                                          └─────────────────────────────┬──────────────────────────┘
                                                                                        v
                                                                        GitHubCalendarGrid renders
                                                                        - Title: "{total} Contributions in the Last Year"
                                                                        - If is_mock: "Sample Activity" badge
                                                                        - Squares: <div class="calendar-day-cell level-{0..4}">
                                                                          with hover tooltip "{count} contributions on {date}"
```

---

### 5.3 Flow 3 — Projects Section (`GET /api/projects`)

```mermaid
flowchart TD
    A["ProjectsSection mounts -> useEffect -> fetchProjects()"] --> B["Browser GET /api/projects"]
    B --> C{"Backend TTLCache has 'projects_list'?"}
    C -- Yes --> R["Return cached ProjectsResponse (200)"]
    C -- No --> D{"settings.GITHUB_TOKEN set?"}
    D -- No --> F["_fallback()"]
    D -- Yes --> E["GET /user/repos pages 1..10 (per_page=100, timeout=5.0s)"]
    E --> G{"All pages returned HTTP 200 list?"}
    G -- No / Exception --> F
    G -- Yes --> H["select_projects: filter owner == GITHUB_USERNAME, not private, not fork, not archived, has name & html_url"]
    H --> I["Sort by pushed_at desc, then stars desc (stable) -> take top 5 -> map 4 fields"]
    I --> J["Atomic write to data/projects_snapshot.json (.tmp + os.replace)"]
    J --> K["Build source='live', is_mock=False"]
    K --> Z["set_cached('projects_list', response) -> return 200"]

    F --> L{"Read disk snapshot (data/projects_snapshot.json) OK?"}
    L -- Yes --> M["source='snapshot', is_mock=True"]
    L -- No --> N["Read app/fixtures/projects_fallback.json ([]) -> source='fixture', is_mock=True"]
    M --> Z
    N --> Z

    R --> O["Frontend api.js receives response"]
    Z --> O
    O --> P{"projects array non-empty?"}
    P -- Yes --> Q["Save array to localStorage 'portfolio_projects_cache' -> render rows"]
    P -- No (or network error caught) --> S{"localStorage has saved projects?"}
    S -- Yes --> T["Render localStorage list (source='local_cache', is_mock=true)"]
    S -- No --> U["Render empty state message (source='offline'/'fixture', zero invented projects)"]
```

**Frontend rendering (`ProjectsSection.jsx`):** Each row shows:
- Left: `proj.name`
- Middle: `proj.description` (omitted if null) + language badge `proj.language` (omitted if null)
- Right: `<Github />` icon button linking to `proj.html_url` (`target="_blank" rel="noopener noreferrer"`)
- Bottom: static `All Projects ->` link to `https://github.com/myrson2?tab=repositories` (not fetched from API).

---

### 5.4 Flow 4 — Schedule Meeting Modal (`POST /api/contact/send`)

```mermaid
sequenceDiagram
    autonumber
    actor V as Visitor
    participant M as ScheduleMeetingModal
    participant A as api.js (sendContact)
    participant E as FastAPI contact.py
    participant R as IPRateLimiter (RAM TTLCache)
    participant ES as EmailService
    participant RS as Resend API

    V->>M: Fill name, email, date, notes -> click Confirm Request
    M->>M: Client check: name.trim() & email.trim() non-empty (else error state immediately)
    M->>M: loading = True, uiState = 'idle'
    M->>A: sendContact({name, email, preferred_date, notes})
    A->>E: POST /api/contact/send (JSON body)

    alt Body fails Pydantic rules (bad email, missing name, notes > 2000)
        E-->>A: HTTP 422 {detail: [{msg: ...}, ...]}
        A-->>M: {status: 'error', message: first detail msg}
        M->>M: uiState='error' -> red alert + mailto link
    else Body valid -> rate limiter runs
        E->>R: check(request) by request.client.host
        alt count >= 3 in 15-min TTL window
            R-->>E: raise HTTPException 429
            E-->>A: HTTP 429 {detail: "Too many requests..."}
            A-->>M: {status: 'rateLimit', message: "Too many requests..."}
            M->>M: uiState='rateLimit' -> amber warning alert
        else count < 3 -> increment count (resets 15-min TTL)
            E->>ES: email_service.send(payload)
            alt RESEND_API_KEY is empty
                ES-->>E: status='mock', message='Email delivery skipped...'
                E-->>A: HTTP 200 {status: 'mock', ...}
            else RESEND_API_KEY is set
                ES->>RS: asyncio.to_thread(resend.Emails.send, params)
                alt Resend succeeds
                    ES-->>E: status='sent', message='Email delivered successfully'
                    E-->>A: HTTP 200 {status: 'sent', ...}
                else Resend raises Exception
                    ES-->>E: raise HTTPException 503 'Delivery failed...'
                    E-->>A: HTTP 503 {detail: 'Delivery failed...'}
                    A-->>M: {status: 'error', message}
                end
            end
            A-->>M: {status: 'sent' or 'mock', message}
            M->>M: uiState='success' -> green box, reset form & close modal after 3s
        end
    end
    M->>M: finally loading = False
```

**Key insight for teaching:** Notice that **FastAPI dependency/body validation happens before your `async def send_contact(...)` function body executes**. Because `payload: ContactSendRequest` is a function parameter, FastAPI inspects it first. If it's invalid, FastAPI itself raises `RequestValidationError` → serialized as `422`, and `rate_limiter.check(request)` is never reached.

---

### 5.5 Flow 5 — Health Check, Render Cold Starts & Legacy Placeholder

- **Render deploy & health gate:**
  - Render builds `backend/Dockerfile` (`python:3.12-slim`, installs `uv`, installs `requirements.txt`, runs `uvicorn app.main:app --host 0.0.0.0 --port 8000`).
  - Render polls `GET /api/health` (`render.yaml` `healthCheckPath: /api/health`). Until it returns `200 {"status": "ok", ...}`, Render withholds traffic from a broken deploy.
  - CI (`.github/workflows/ci-cd.yml`) runs backend pytest and frontend lint/vitest/build before deploys on `main` (with `CACHE_TTL_SECONDS: "900"` in CI env).
- **Free-tier spin-down (cold start):**
  - `render.yaml` uses `plan: free`. On free Render web services, inactivity spins the service down; waking it up takes tens of seconds (~30–50s noted in project specs).
  - During that window, `fetch('/api/...')` either waits, times out at an edge proxy, or fails. Your frontend's design absorbs this: `AboutSection` shows `—` or falls back to `localStorage`/static sample data, `GitHubCalendarGrid` shows loading/fallback, and `ProjectsSection` serves `localStorage` projects instead of showing a broken page.
- **Legacy `POST /api/contact/placeholder`:**
  - Exists in backend and `api.js`, covered by `test_contact.py`, returns `201` confirmation JSON without sending mail or rate-limiting.
  - No UI path calls it — it is retained from Milestone 1 and kept green in tests. Treat `/api/contact/send` as the one real contact flow.

---

## 6. Design Trade-offs, Failure Modes & Documentation Drift

### 6.1 What This Design Does Well

1. **Predictable frontend contracts:** Every read endpoint returns the exact same Pydantic shape whether live or offline (`is_mock` flag unifies them). UI components rarely need `try/catch` around rendering.
2. **Defense in depth against upstream failure:** Backend TTL cache → last-good memory (calendar) / atomic disk snapshot (projects) → committed fixtures → browser `localStorage` → static JS constants. Multiple independent layers must all fail before a visitor sees a blank page.
3. **Real secret isolation:** Zero tokens in frontend code or build artifacts; `.dockerignore` prevents baking `.env` into Docker images; tests explicitly assert `RESEND_API_KEY` never leaks into responses.
4. **Concurrency where it counts:** `asyncio.gather` fetches profile and commits in parallel inside a single 6-second timeout window, replacing the retired ~7s background commit scan architecture.
5. **Strong architectural guardrails:** ADR-0001 + constitution amendment log prevent future agents from reintroducing the retired `OverviewState` / `BackgroundTasks` / `49` counter design.

### 6.2 Real-World Failure Modes & Sharp Edges (Good to Know)

Knowing *where the current design can bite you* is how you level up from understanding code to engineering judgment:

1. **Fallback "sticky cache" effect (availability vs. freshness):** Both overview and calendar cache fallback responses for `CACHE_TTL_SECONDS` (15 min on Render). A brief 2-second GitHub blip can pin mock data in RAM for 15 minutes.
2. **Cold-cache thundering herd (no request coalescing):** If 50 visitors hit an expired `overview_myrson2` key at the exact same moment, there is no per-key `asyncio.Lock` to deduplicate fetches. All 50 cache misses can fire `asyncio.gather` bursts toward GitHub simultaneously (bounded only by GitHub's rate limit and the 6s timeout). ADR-0001 deliberately bans refresh locks on overview for simplicity, accepting this trade-off.
3. **`localStorage` never expires:** Browser caches for overview and projects have no TTL. A returning visitor offline (or receiving `is_mock: true`) could see months-old project list or repo/commit numbers labeled only with a subtle sample note.
4. **`/api/contact/send` "mock" looks like success in the UI:** If `RESEND_API_KEY` is accidentally unset in production, the backend returns HTTP `200 {"status": "mock"}` and `ScheduleMeetingModal` shows the **green "Request Received!" success box** and closes after 3 seconds. The visitor believes Jose received their message, but no email was sent. (Great local-dev feature; risky silent failure if a prod env var is missing.)
5. **IP rate limiter behind a reverse proxy:** `IPRateLimiter` reads `request.client.host`. If proxy forwarding headers are not handled as expected on Render, all visitors could appear to come from one proxy IP — meaning **3 total contact submissions per 15 minutes site-wide** would trigger `429` for everyone. It is also per-process RAM, so it resets on every deploy/restart.
6. **Projects sequential pagination budget:** `project_service.py` loops up to 10 pages of `/user/repos` with a 5s per-page timeout. With hundreds of private+public owned repos, worst-case upstream latency can exceed typical reverse-proxy gateway timeouts.
7. **Unescaped user text inside email HTML:** `email_service.py` interpolates `request.name` and `request.notes` directly into an HTML f-string without HTML-escaping. A user entering `<b>` or HTML tags in `notes` will inject markup into the email rendered in Jose's inbox (not into your website DOM — your React UI escapes text by default — but still worth sanitizing if hardened).
8. **Open `?username=` proxy on GitHub endpoints:** Anyone can pass `?username=someoneelse` to `/api/github/overview` and `/api/github/calendar`, making your backend spend its `GITHUB_TOKEN` quota fetching third-party profiles and filling up to 100 cache slots.

### 6.3 Documentation Drift vs. Actual Code

When learning the system, trust **source code + ADR-0001 + `specs/constitution.md`** over older prose. Here are the specific places where docs disagree with running code today:

| Document Location | What the Stale Doc Says | What the Code Actually Does |
| :--- | :--- | :--- |
| `README.md` lines 180–181 (API Endpoints table) | `GET /api/projects` = "Curated showcase summaries (`eMSME`, `colorgame`)" and `GET /api/projects/{slug}` = "Five-tab case study; 404 for retired slugs". | `/api/projects` returns **live top-5 public non-fork repos from GitHub** (`source: live/snapshot/fixture`). `/api/projects/{slug}` was **deleted** (returns 404 always; no route exists). `ProjectDeepDiveModal` was deleted on 2026-11-25. |
| `specs/roadmap.md` Milestone 2 Exit Criteria #2 (line 69) | Requires `#project/{slug}` links opening 5-tab modals and `equiptrack` → 404. | Historical M2 exit criteria; the deep-dive modal feature was retired in the Nov 25 owned-repo refactor. |
| `specs/tech-stack.md` boundary diagram (line 59) & `AGENTS.md` endpoint list (lines 70–73) | Diagram shows generic `/api/contact`; `AGENTS.md` lists `POST /api/contact/placeholder` and omits `/api/contact/send` and `GET /api/projects`. | Real mounted endpoints are `/api/contact/send` (active UI), `/api/contact/placeholder` (legacy), and `/api/projects` (active UI), all under `/api`. |
| `backend/.env.example` lines 8–9 comment | Says set PAT to `"All repositories"` + Metadata read-only *"to include private repositories in the total_repos counter."* | Outdated per ADR-0001. `total_repos` is **strictly `public_repos`** from `GET /users/{username}`. Token only needs public read access (Metadata read-only); private repos are never counted in `total_repos`. |
| `POST /api/contact/placeholder` success message (`contact.py:36`) | `"Full email delivery activates in Milestone 2."` | M2 email delivery is already live via `/api/contact/send`. Placeholder text is leftover M1 wording. |
| `README.md` tests count (lines 163, 167) | Mentions 31 backend / 21 frontend tests. | Current suites run **69 backend** and **34 frontend** tests (verified passing on 2026-12-28). |

---

## 7. How the API Is Tested

The test suite is designed around the API's #1 rule: **resilience must be deterministic and provable without hitting real external APIs.**

### Backend (`backend/tests/`) — 69 passing tests

| Test File | What It Proves |
| :--- | :--- |
| `test_health.py` | `GET /api/health` returns `200` and `status: "ok"`. |
| `test_cors.py` | `OPTIONS` preflight succeeds for allowed origins and is rejected for disallowed origins. |
| `test_github_overview.py` | Forces `GITHUB_TOKEN = ""` via `monkeypatch` (so a real developer `.env` token never pollutes CI results); asserts `40`/`370` fixture shape, `is_mock: true`, and that two calls return the identical `cached_at` (proving cache hit on 2nd call). |
| `test_github_live.py` | Patches `httpx.AsyncClient` with an offline `httpx.MockTransport` handler and monkeypatches `settings.GITHUB_TOKEN`. Proves: REST + GraphQL run concurrently (`asyncio.gather`), `Bearer` header attached, `timeout=6.0` used, `/user/repos` never called for overview, warm cache makes zero upstream HTTP calls (`forbid_http`), every REST/GraphQL failure matrix returns atomic `40`/`370` (never mixed halves), fallbacks are TTL-cached, and calendar mapping works. |
| `test_github_calendar.py` | Calendar fallback behavior and deterministic fixture responses. |
| `test_github_transport.py` | `GitHubTransport` pagination (`Link` header `next`/`last` parsing, `max_pages`, `empty_status`), `get_repo_meta` defaults, `get_owned_repo_count` (tested at transport level only — **not** wired into overview runtime). |
| `test_projects.py` | Top-5 selection, filtering out private/fork/archived/other-owner repos, sorting tie-breaks, snapshot atomic write/read fallback, fixture fallback, and `projects_list` caching. |
| `test_contact.py` | Resend mocked with `unittest.mock.patch("resend.Emails.send")`: `sent` on success, `mock` with empty key, `422` on bad email / missing name / 2001-char notes, `429` on 4th request (autouse fixture calls `IPRateLimiter.reset()` before and after each test so tests don't leak rate-limit state), `503` when Resend raises, secret key never leaked, and legacy placeholder `201`. |

**Reusable test patterns to steal for future endpoints:**
- Always clear shared state in autouse fixtures (`clear_cache()`, `IPRateLimiter.reset()`) so test order doesn't change outcomes.
- Override `settings` fields with `monkeypatch.setattr(settings, "GITHUB_TOKEN", ...)` and let `monkeypatch` restore them automatically.
- Never let unit tests make real network calls (`httpx.MockTransport` + fake clients in `tests/fakes.py`).

### Frontend (`frontend/src/__tests__/`) — 34 passing tests

Vitest + React Testing Library + `jsdom` (configured in `vite.config.js` `test` block with `globals: true` and `setupTests.js`):
- `AboutSection.test.jsx` (18 tests): `formatStatCount` boundaries (`—`, `0`, `1,420`, `9,999`, `10k+`, `12k+`), 2-panel rendering, fallback notice, and `fetchGitHubOverview` caching/username matching/static fallback/storage-throw resilience (you'll see `console.warn` stderr noise in test output from these intentional failure tests — that's expected).
- `ProjectsSection.test.jsx` (4 tests): row rendering and empty/offline handling.
- `ScheduleMeetingModal.test.jsx` (4 tests): validation and modal feedback states.
- `GitHubCalendarGrid.test.jsx` (2), `ProfileHeader.test.jsx` (3), `CertificationsCarousel.test.jsx` (3).

---

## 8. Quick-Reference Cheat Sheet

### Run Locally (Windows-safe, per `AGENTS.md` §4)

```powershell
# Terminal 1 — Backend on port 8001 (matches Vite proxy; avoids local PostgreSQL on 8000)
cd backend
uv run uvicorn app.main:app --reload --port 8001

# Terminal 2 — Frontend on port 5173 (proxies /api -> http://127.0.0.1:8001)
cd frontend
npm run dev
```

### Try the Endpoints

```powershell
# Liveness + docs
curl http://127.0.0.1:8001/api/health
# Swagger UI: http://localhost:8001/docs

# GitHub telemetry (without backend GITHUB_TOKEN these return is_mock: true)
curl "http://127.0.0.1:8001/api/github/overview?username=myrson2"
curl "http://127.0.0.1:8001/api/github/calendar?username=myrson2"
curl "http://127.0.0.1:8001/api/projects"

# Live contact send (returns status "mock" if RESEND_API_KEY is unset)
curl -X POST "http://127.0.0.1:8001/api/contact/send" `
  -H "Content-Type: application/json" `
  -d '{\"name\":\"Jane Doe\",\"email\":\"jane@example.com\",\"preferred_date\":\"2026-12-30\",\"notes\":\"Coffee chat\"}'
```

### Status Codes at a Glance

| Code | Meaning in This API | Where You See It |
| :--- | :--- | :--- |
| `200` | OK — includes **both live and fallback data** on read endpoints, and `sent`/`mock` on contact send. Always check `is_mock` or `status` field on reads! | All `GET` endpoints, `POST /api/contact/send` |
| `201` | Created — legacy placeholder acknowledgement only (nothing persisted). | `POST /api/contact/placeholder` |
| `404` | Not Found — unknown route or removed `GET /api/projects/{slug}`. | Any unmounted path |
| `422` | Request body failed Pydantic validation (`detail` is a **list**). | `POST /api/contact/*` |
| `429` | IP rate limit exceeded: >3 sends per 15 min (`detail` is a **string**). | `POST /api/contact/send` |
| `503` | Downstream Resend email delivery failed (`detail` is a **string**). | `POST /api/contact/send` |

### Flags & Provenance Fields at a Glance

| Field | Values | Meaning |
| :--- | :--- | :--- |
| `is_mock` (backend) | `false` / `true` | `false` = verified live GitHub data. `true` = fixture, last-good, or snapshot data (even if real historical data, it is labeled mock/sample to signal it is not freshly verified). |
| `status` (contact response) | `"sent"` / `"mock"` / `"error"` | `"sent"` = email handed to Resend; `"mock"` = skipped because no `RESEND_API_KEY`; `"error"` = client-synthesized error object (backend uses HTTP `429`/`503` with `detail` instead). |
| `source` (projects) | `"live"` / `"snapshot"` / `"fixture"` (backend); `"local_cache"` / `"offline"` (frontend) | Exact provenance of the project list. |
