# specification.md - GitHub Telemetry Closeout & Guardrails

- **Feature folder:** `specs/feature/2026-12-25-github-telemetry-closeout/`
- **Milestone:** Milestone 1 follow-up closeout (Workstream 2/3, per `specs/roadmap.md`) - telemetry consistency/guardrails; not M2 CI/CD, not M3 AI sandbox
- **Governed by:** [`specs/constitution.md`](../../constitution.md), [`specs/mission.md`](../../mission.md), [`specs/roadmap.md`](../../roadmap.md), [`specs/tech-stack.md`](../../tech-stack.md), [`AGENTS.md`](../../../AGENTS.md)
- **Status:** Approved (2026-12-25); implementation pending
- **Date:** 2026-12-25

## 1. Context & Motivation
The GitHub telemetry deepening (shared transport, `OverviewState` freshness, truthful `is_mock`, last-good fallback) is implemented on `main`, but closeout gaps remain: `project_service.py` still uses a direct `httpx` + `_headers()` seam instead of the shared `GitHubTransport`/`get_repo_meta` module; the live-service test matrix was narrowed during conflict reconciliation (backend 40 passed) below the deepened contract target; and retro guardrails need to be codified as the verified baseline. This feature closes those gaps without changing user-facing API contracts or M1 scope (see `specs/roadmap.md` Workstream 2/3, `specs/constitution.md` resilience/zero-secret rules).

## 2. Approaches Considered & Decision
- **A. One GitHub module + restored contract matrix + baseline guardrails (SELECTED).** Migrate catalog fetches to `GitHubTransport`/`get_repo_meta`; restore full deepened telemetry matrix; keep `backend/tests/fakes.py` as the shared HTTP double; verify/document existing guardrails. Small, mechanical, preserves contracts.
- **B. Keep direct `httpx` in `project_service.py` and only add tests.** Rejected: leaves two GitHub seams/timeout/header behaviors to drift and keeps a private `_headers()` dependency.
- **C. Add ESLint/Ruff/Husky now.** Rejected for this closeout: new deps/config risk and monorepo hook complexity; baseline guardrails already remove the fake-green signal. Can be a later retro follow-up.

## 3. Goals, Non-goals, and Anti-goals
**Goals**
- One GitHub module: telemetry and catalog both use `GitHubTransport`/`get_repo_meta`.
- Full deepened telemetry contract guarded by tests (transport + telemetry + catalog seams).
- Shared test double convention (`backend/tests/fakes.py`).
- Verified baseline guardrails and Windows-safe commands documented.

**Non-goals**
- New frontend/API fields or endpoint changes.
- ESLint/Ruff adoption or Husky/pre-commit installation (unless separately approved).
- Performance tuning beyond existing TTL/background-refresh design.

**Anti-goals (M1 scope discipline)**
- No DB/ORM/Redis, no auth/JWT/cookies, no Three.js/canvas, no live calendar booking, no secrets in client.

## 4. User Stories
- **US-1 (One seam):** GIVEN the backend fetches GitHub data, WHEN telemetry or catalog code needs REST/GraphQL/meta access, THEN it uses `app.core.github_transport.GitHubTransport` (and `get_repo_meta`) rather than ad-hoc `httpx` calls or private header helpers.
- **US-2 (Truthful telemetry):** GIVEN a deferred/failed commit scan or missing repo-count/public_repos, WHEN `/api/github/overview` responds, THEN the payload is HTTP 200 with `is_mock: true` (Sample telemetry) and fixture/last-good values as defined; live success returns `is_mock: false`.
- **US-3 (Resilience):** GIVEN GitHub returns 401/403/429/timeout/malformed JSON or refresh fails, WHEN overview/calendar/projects are requested, THEN the service returns cached last-good or fixture data with HTTP 200 (never 500) and no leaked secrets.
- **US-4 (Guardrails):** GIVEN a developer/CI runs verification on Windows or Linux, WHEN they run the documented commands/gates, THEN frontend lint/test/build and backend tests/compile checks execute deterministically (no fake-green lint).

## 5. Functional Requirements
- **FR-1 (Transport seam):** `backend/app/services/project_service.py` uses `GitHubTransport` for repo/meta fetches and `get_repo_meta` (or equivalent transport method) for enrichment; removes direct dependency on `GITHUB_API`/`_headers()` from `github_service.py`. Public response shape and fallback behavior remain unchanged.
- **FR-2 (Overview contract):** `GitHubService.get_overview/get_calendar` keep shared-transport behavior: single TTL `OverviewState(response, commits_live, repos_from_fixture)` per username; background refresh when `BackgroundTasks` provided; inline refresh when absent; per-user lock (bounded/cleaned); last-good fallback flagged Sample telemetry.
- **FR-3 (`is_mock` invariant):** `is_mock` is `true` for any fixture-derived value (no token, upstream failure, deferred commit scan, failed/unknown commit scan, missing `public_repos`/owned-count fallback). `is_mock` is `false` only for fully live values.
- **FR-4 (Tests):** Backend tests cover transport normalization (Link pagination/page-size fallback, 401/403/429/timeout, bad JSON, 409 empty repo, GraphQL timeout, repo meta defaults), telemetry (deferred→promoted refresh, inline live, no-token, auth/upstream failure fallback, warm live no-upstream call, warm Sample telemetry reschedules refresh, concurrent refresh lock, failed background scan preserves last-good Sample telemetry, fork skip/empty-repo counting), and catalog (enrichment, cache, fixture/snapshot fallback) using `backend/tests/fakes.py`.
- **FR-5 (Guardrails/docs):** `AGENTS.md` §4 contains Windows-safe backend test/startup commands; `frontend/package.json` lint is a real check (no echo); `.github/workflows/ci-cd.yml` runs lint + frontend build/tests and backend `uv run python -m pytest tests -v` + `uv run python -m compileall app tests`; `scripts/verify.ps1` and `scripts/verify.sh` run backend tests + frontend tests + frontend build.

## 6. Non-Functional Requirements
- **Security:** No token in frontend bundle/logs; `GITHUB_TOKEN` only via `app/core/config.py` settings; tests never require real secrets.
- **Resilience:** 5s REST / 6s GraphQL timeouts owned by transport; malformed JSON normalized; no 500 on upstream failure.
- **Determinism:** tests use fake transport/client fixtures and cached-state setup; no network.
- **Scope/Time:** <2h, same-day; no schema/DB, no new deps required for Option A.

## 7. Acceptance Criteria Checklist
- [ ] `backend/app/services/project_service.py` has no direct `httpx` GitHub URL/header logic; uses `GitHubTransport`/`get_repo_meta`.
- [ ] `rg "GITHUB_API|_headers\(" backend/app/services/project_service.py` returns no matches (or only removed/unused import eliminated).
- [ ] Overview/calendar still pass contract tests for deferred/live/fallback/lock/warm-cache paths.
- [ ] Any fixture-derived overview value yields `is_mock: true`.
- [ ] `backend/tests/fakes.py` is the shared HTTP double used by transport/telemetry/catalog tests (no duplicate fake classes).
- [ ] `cd backend; uv run python -m pytest tests -q` passes (target: deepened matrix restored, >= prior deepened coverage including transport+telemetry+catalog).
- [ ] `cd frontend; npm run lint` passes (real check).
- [ ] `cd frontend; npm test -- --run` passes.
- [ ] `cd frontend; npm run build` passes.
- [ ] `scripts/verify.ps1`/`.sh` exist and run the same gates.
- [ ] No DB/auth/3D/new endpoints/secrets-in-frontend changes.
