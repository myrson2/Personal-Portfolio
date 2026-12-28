# validation.md - GitHub Telemetry Closeout & Guardrails

- **Feature folder:** `specs/feature/2026-12-25-github-telemetry-closeout/`
- **Milestone:** M1 Workstream 2/3 follow-up closeout
- **Governed by:** [`specs/constitution.md`](../../constitution.md), [`AGENTS.md`](../../../AGENTS.md)
- **Status:** Draft (pending implementation)

## 1. Automated Test Matrix

| # | Test file / check | Coverage target | Key cases / invariants |
|---|---|---|---|
| V1 | `backend/tests/test_github_transport.py` | Transport seam | Link pagination; page-size fallback; 401/403/429/timeout => `None`/safe default; 409 empty repo => `[]`; bad JSON normalized; GraphQL timeout 6s applied; repo meta defaults |
| V2 | `backend/tests/test_github_live.py` | Telemetry freshness contract | no-token Sample telemetry; deferred Sample then background promotion to Live; inline live (no background_tasks); 401/403 upstream fallback; warm live no upstream call; warm Sample telemetry reschedules refresh; failed background scan keeps last-good Sample telemetry; concurrent refresh lock; fork skip; 409 empty repo counted 0 |
| V3 | `backend/tests/test_github_live.py` | Calendar contract | live GraphQL maps levels; fallback/401/403/429/timeout/no-token => Sample telemetry; last-good cache |
| V4 | `backend/tests/test_projects.py` | Catalog seam | uses transport/meta seam; enrichment defaults; cache hit; snapshot/fixture fallback; no direct header/URL duplication |
| V5 | `frontend` lint/test/build | Guardrail baseline | `npm run lint` real check; `npm test -- --run`; `npm run build` |
| V6 | CI/verify scripts | Automation | workflow runs backend pytest+compileall and frontend lint/test/build; `scripts/verify.ps1|.sh` equivalent |

## 2. Reference Fixtures / Deterministic Values
- Overview fallback fixture: `backend/app/fixtures/github_overview_fallback.json` (`total_repos=40`, `total_commits=370`, `is_mock=true`).
- Calendar fallback fixture: `backend/app/fixtures/github_calendar_fallback.json`.
- Sample telemetry fallback repo count when missing: `DEFAULT_TOTAL_REPOS = 49`.
- Fake transport via `backend/tests/fakes.py` (`FakeResponse`, `FakeClient`).

## 3. Mandatory Constitution Compliance Matrix

| Rule ID (constitution) | Invariant | Enforcement | Verification |
|---|---|---|---|
| Zero Client Secret Leakage | No `GITHUB_TOKEN`/secrets in frontend or tests | token only in `app/core/config.py`/env; fakes in tests | code review; `rg "GITHUB_TOKEN" frontend/src frontend/dist` (dist audit when built) |
| Backend as Gateway | Frontend never calls GitHub directly | FastAPI endpoints/services only | existing endpoint tests + code review |
| CORS Invariants | Only allowed origins | existing `CORSMiddleware`/settings | `backend/tests/test_cors.py` |
| Input Validation | Pydantic response models | existing models unchanged | pytest suite |
| In-Memory TTL Cache | TTL-governed cache; single overview state | `cachetools` + `OverviewState` | V2 cache tests |
| Upstream Resilience / Sample telemetry | Fixture-derived => `is_mock:true`; 200 on upstream failure | transport normalization + service fallback | V1/V2/V3/V4 |
| Scope Discipline M1 | No DB/auth/3D/live booking | no new deps/endpoints | diff review |
| M2+ boundary | No CI deploy/product feature expansion beyond guardrails baseline | Option A only | diff review |

## 4. Manual QA & Exploratory Testing Runbook
1. `cd backend; uv run python -m pytest tests -q` (Windows-safe) - expect all pass.
2. `cd frontend; npm run lint` - real check passes.
3. `cd frontend; npm test -- --run` and `npm run build` - pass.
4. `pwsh -NoProfile -File scripts/verify.ps1` - all gates pass.
5. Optional smoke: `cd backend; uv run uvicorn app.main:app --reload --port 8001`; hit `/api/health`, `/api/github/overview?username=myrson2`, `/api/github/calendar?username=myrson2`, `/api/projects`, `/docs` (200, JSON, no 500).
6. Confirm no secret leakage: `rg -n "GITHUB_TOKEN|ghp_|github_pat_" frontend/src`.
