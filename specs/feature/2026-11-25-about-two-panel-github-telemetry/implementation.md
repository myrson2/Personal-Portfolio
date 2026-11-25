# implementation.md
## FEAT-ABOUT-TWO-PANEL-TELEMETRY — Two-Panel Proof-of-Work Stat Bar & Accurate GitHub Telemetry

- **Feature ID**: `FEAT-ABOUT-TWO-PANEL-TELEMETRY`
- **Milestone**: Post-M2 maintenance
- **Date**: 2026-11-25

---

## Architectural & Visual Overview

### Visual Layout (Desktop `>= 768px` & Mobile `< 768px`)

```text
About        I am a full-stack engineer who turns messy business workflows into clean,
(left col)   scalable software...

             Beyond professional work, I build side projects for the joy of learning...

             github / linkedin / facebook / instagram
             ─────────────────────────────────────────────────────────────────────────
             40                                  │  370
             Repositories                        │  Commits
```

While `overviewData === null` (initial request in flight):

```text
             ─────────────────────────────────────────────────────────────────────────
             —                                   │  —
             Repositories                        │  Commits
```

### Backend & Browser Data Flow

```text
App mount ──▶ fetchGitHubOverview('myrson2') ──▶ GET /api/github/overview?username=myrson2
                                                             │
                                                FastAPI github router
                                                             │
                                                             ▼
                                              GitHubService.get_overview(username)
                                                             │
                                             ┌── TTL cache hit (overview_{u})? ──yes──▶ return cached
                                             │no
                                             ▼
                                    GITHUB_TOKEN set? ──no────────────────────────────┐
                                             │yes                                     │
                                             ▼                                        │
                            asyncio.gather(                                           │
                              GET  /users/{username},                                 │
                              POST /graphql { contributionsCollection                 │
                                              { totalCommitContributions } }          │
                            )                                                         │
                                             │                                        │
                              Both 200 + valid ints? ──no / 401 / 403 / 429 / timeout ┤
                                             │yes                                     ▼
                                             ▼                             _load_fallback_overview()
                            total_repos   = user["public_repos"]           (40 repos, 370 commits,
                            total_commits = totalCommitContributions        is_mock = true)
                            is_mock       = false                                     │
                                             │                                        │
                                             └──────────────┬─────────────────────────┘
                                                            ▼
                                             set_cached(overview_{u}, response)
                                                            │
                                                            ▼
Frontend fetchGitHubOverview() ◀────────────────────────────┘
        │
        ├── HTTP 200 & is_mock === false
        │       └── write localStorage('portfolio_overview_cache') ──▶ return live payload
        │
        └── HTTP 200 & is_mock === true  OR  network / HTTP error
                ├── localStorage has matching username? ──yes──▶ return { ...cached, is_mock: true }
                └── no ────────────────────────────────────────▶ return static fallback (40 / 370, is_mock: true)
```

---

## Files to Change

| File | Action | Purpose |
|------|--------|---------|
| `backend/app/services/github_service.py` | Rewrite | Replace multi-repo REST pagination + `BackgroundTasks` + `/user/repos?visibility=all` with concurrent `_fetch_user()` + `_fetch_annual_commits()` GraphQL query; preserve `get_calendar()` intact. |
| `backend/app/api/endpoints/github.py` | Edit | Remove `BackgroundTasks` injection from `get_github_overview`; call `await GitHubService.get_overview(target_user)`. |
| `backend/app/fixtures/github_overview_fallback.json` | Edit | Update `"total_repos"` from `49` to `40`; retain `"total_commits": 370`. |
| `backend/tests/test_github_live.py` | Rewrite | Test concurrent REST + GraphQL live success (`public_repos` + `totalCommitContributions`), partial failure fallback (REST OK + GraphQL error/401/429 → fallback), GraphQL `errors` array handling, and TTL cache hit without re-querying upstream. |
| `backend/tests/test_github_overview.py` | Edit | Update fallback assertion `data["total_repos"] == 40` and `data["total_commits"] == 370`. |
| `frontend/src/components/About/AboutSection.jsx` | Edit | Remove `Tech Stacks` and `Hackathons` panels; add `formatStatCount()` (`'—'` when nullish, `toLocaleString('en-US')` for `< 10,000`, `k+` for `>= 10,000`); render `Repositories` then `Commits`. |
| `frontend/src/styles/layout.css` | Edit | Change `.stat-bar` from `repeat(4, 1fr)` to `repeat(2, 1fr)`; remove stale 4-item `:nth-child` divider overrides under `@media (max-width: 767.98px)`. |
| `frontend/src/services/api.js` | Edit | Add `OVERVIEW_CACHE_KEY = 'portfolio_overview_cache'` read/write helpers inside `fetchGitHubOverview()`; align static fallback `total_repos` to `40`. |
| `frontend/src/__tests__/AboutSection.test.jsx` | Rewrite | Assert 2 panels (`Repositories`, `Commits`), absence of `Tech Stacks`/`Hackathons`, `'—'` placeholder when `overviewData` is `null`, exact comma-formatted counts (`1,420`, `9,999`), `10k+` threshold (`10,000`, `12,500`), fallback notice when `is_mock: true`, and `fetchGitHubOverview` `localStorage` caching behavior. |

---

## Key Contracts & Implementation Details

### 1. Upstream GitHub Queries (`backend/app/services/github_service.py`)

- **REST User Profile**:
  `GET https://api.github.com/users/{username}` with `_headers()` (`Accept: application/vnd.github.v3+json`, `Authorization: Bearer {GITHUB_TOKEN}`).
  Extracts `public_repos` (must be `int` and not `bool`).

- **GraphQL Annual Commits**:
  `POST https://api.github.com/graphql` with `_headers()` and body:
  ```json
  {
    "query": "query($login: String!) { user(login: $login) { contributionsCollection { totalCommitContributions } } }",
    "variables": { "login": username }
  }
  ```
  Validates `res.status_code == 200`, `not body.get("errors")`, and extracts `body["data"]["user"]["contributionsCollection"]["totalCommitContributions"]` (must be `int` and not `bool`).

- **Concurrent Execution**:
  ```python
  async with httpx.AsyncClient(timeout=6.0) as client:
      user, annual_commits = await asyncio.gather(
          _fetch_user(client, username, headers),
          _fetch_annual_commits(client, username, headers),
      )
  ```
  If `user is None` or `annual_commits is None` or `not isinstance(user.get("public_repos"), int)`:
  log warning, load `_load_fallback_overview(username)`, store in TTL cache, and return.

### 2. Endpoint Schema (`GET /api/github/overview`)

`GitHubOverviewResponse` in `backend/app/models/github.py` remains unchanged so existing consumers do not break:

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
  "is_mock": false,
  "cached_at": "2026-11-25T15:00:00+00:00"
}
```

### 3. Frontend Formatting & `localStorage` Logic

- **Counter Formatter (`AboutSection.jsx`)**:
  ```js
  export function formatStatCount(value) {
    if (value == null || Number.isNaN(Number(value))) return '—';
    const num = Number(value);
    if (num >= 10000) {
      return `${Math.floor(num / 1000)}k+`;
    }
    return num.toLocaleString('en-US');
  }
  ```
- **CSS Grid (`layout.css`)**:
  - Desktop `.stat-bar`: `display: grid; grid-template-columns: repeat(2, 1fr); gap: 1.5rem;`
  - Divider `.stat-item:not(:last-child)::after`: renders a single `1px` vertical rule on the right edge of Panel 1 (`Repositories`) on both desktop and mobile.
  - Mobile `@media (max-width: 767.98px)`: remove `.stat-item:nth-child(2)::after` and `.stat-item:nth-child(4)::after` rules that were tailored for the retired 2×2 mobile wrap of 4 items.
- **Browser Cache (`api.js`)**:
  - Key: `const OVERVIEW_CACHE_KEY = 'portfolio_overview_cache';`
  - Stores `{ username, name, bio, avatar_url, html_url, total_repos, total_commits, followers, following, status, cached_at }` whenever `res.ok` and `data.is_mock === false`.
  - When `data.is_mock === true` or `fetch` throws/returns `!res.ok`, reads `portfolio_overview_cache`: if `cached && cached.username?.toLowerCase() === username.toLowerCase()`, returns `{ ...cached, is_mock: true }`; otherwise returns `{ username, total_repos: 40, total_commits: 370, status: 'Online', is_mock: true, cached_at: new Date().toISOString() }`.
