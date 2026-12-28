# implementation.md - GitHub Telemetry Closeout & Guardrails

- **Feature folder:** `specs/feature/2026-12-25-github-telemetry-closeout/`
- **Milestone:** M1 Workstream 2/3 follow-up closeout
- **Governed by:** [`specs/constitution.md`](../../constitution.md), [`specs/tech-stack.md`](../../tech-stack.md), [`specs/roadmap.md`](../../roadmap.md)

## 1. Stack & Tooling
- Backend: FastAPI, httpx, cachetools, Pydantic settings, pytest/pytest-asyncio via `uv`.
- Frontend: React/Vite/Vitest.
- No new dependencies. No DB/migrations.
- Owner/local prerequisite: `.env` with `GITHUB_TOKEN` only for live smoke (tests use fakes).

## 2. Architecture & File Structure
```text
backend/
  app/core/github_transport.py      # shared adapter (timeouts/auth/pagination/JSON normalization/repo meta)
  app/services/github_service.py    # telemetry module (OverviewState, freshness, lock, last-good, sample)
  app/services/project_service.py   # catalog module (owned repos list + enrichment) -> uses transport
  app/api/endpoints/github.py       # /api/github/overview, /api/github/calendar
  tests/fakes.py                    # shared FakeResponse/FakeClient
  tests/test_github_transport.py
  tests/test_github_live.py
  tests/test_projects.py
frontend/
  package.json                      # real lint script
  scripts/check-syntax.mjs
scripts/verify.ps1
scripts/verify.sh
.github/workflows/ci-cd.yml
AGENTS.md                           # §4 Windows-safe commands
```

## 3. Data/State Contract (no DB)
`OverviewState` (in-memory, TTL-cached key `overview_{username}`):
- `response: GitHubOverviewResponse`
- `commits_live: bool`
- `repos_from_fixture: bool`

Catalog cache key: `projects_list` (existing). Snapshot/fixture paths unchanged.

## 4. Core Logic
- **Transport:** `get/get_pages/post_graphql/get_repo_meta/get_owned_repo_count`; normalizes non-200/timeout/bad JSON to safe `None`/empty defaults; applies 5s REST / 6s GraphQL.
- **Overview:** token missing => fixture Sample telemetry (`is_mock:true`). Token present => fetch user + owned repo count (or public_repos fallback). If `background_tasks` present: return deferred response with fallback total_commits, `is_mock:true` (fixture-derived commits), schedule refresh. If absent: compute commits inline; live success => `is_mock:false` unless repos_from_fixture.
- **Refresh:** per-user lock; if locked return; compute commits; on success promote cached OverviewState only when state exists; preserve `repos_from_fixture`; mark `is_mock` true if fixture-derived; store last-good only when not mock.
- **Catalog:** fetch owned repos via transport; on failure return snapshot/fixture; enrich metadata via `get_repo_meta` (defaults on failure); keep response shape.

## 5. API Contracts (unchanged)
- `GET /api/github/overview?username=` -> `GitHubOverviewResponse` (200 always; Sample telemetry on fallback).
- `GET /api/github/calendar?username=` -> `GitHubCalendarResponse` (200 always; Sample telemetry on fallback).
- `GET /api/projects` / `GET /api/projects/{slug}` -> existing project response shapes; 404 for unknown slug.

## 6. Control Flow (mermaid)
```mermaid
sequenceDiagram
  participant FE as Frontend
  participant API as FastAPI endpoint
  participant SVC as GitHubService/ProjectService
  participant T as GitHubTransport
  participant GH as GitHub API
  participant C as TTL Cache

  FE->>API: GET /api/github/overview
  API->>SVC: get_overview(username, background_tasks)
  SVC->>C: get overview_state
  alt fresh state
    C-->>SVC: OverviewState
    SVC-->>API: response (reschedule refresh if stale commits + bg tasks)
  else miss + no token
    SVC-->>API: fixture response (is_mock=true)
  else miss + token
    SVC->>T: get /users/{username} (+ repo count)
    T->>GH: REST (5s)
    GH-->>T: JSON/failure
    T-->>SVC: normalized result
    alt failure
      SVC->>C: cache sample/last-good
      SVC-->>API: Sample telemetry 200
    else success
      SVC-->>API: deferred/live response
      SVC->>T: refresh_commits (bg/inline)
    end
  end
```

## 7. Failure Handling & HTTP Exceptions
| Scenario | Status | Behavior |
|---|---:|---|
| GitHub 401/403/429/timeout/bad JSON | 200 | Sample telemetry / last-good cached payload, `is_mock:true` |
| Empty repo commits (409) | 200 | count as 0 |
| Commit scan fails mid-way | 200 | keep last-good/deferred sample; do not promote false live |
| Projects upstream failure | 200 | snapshot or fixture fallback |
| Unknown project slug | 404 | existing `Project not found` detail |

## 8. Migrations & Test Strategy
- No DB migrations.
- Tests are deterministic, network-free, use `FakeResponse/FakeClient` from `backend/tests/fakes.py`.
- Commands (Windows-safe): `cd backend; uv run python -m pytest tests -q`; `cd frontend; npm test -- --run`; `cd frontend; npm run build`.
