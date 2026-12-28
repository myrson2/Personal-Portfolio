# plan.md - GitHub Telemetry Closeout & Guardrails (Same-day, <2h)

- **Feature folder:** `specs/feature/2026-12-25-github-telemetry-closeout/`
- **Milestone:** M1 Workstream 2/3 follow-up closeout
- **Governed by:** [`specs/constitution.md`](../../constitution.md), [`AGENTS.md`](../../../AGENTS.md)
- **Spec:** [`specification.md`](./specification.md)

## Goal
Restore the full deepened telemetry contract, unify catalog on `GitHubTransport`, and codify baseline guardrails with deterministic tests.

## Architecture
One GitHub module: `app/core/github_transport.py` (adapter/seam) used by `app/services/github_service.py` (telemetry freshness module) and `app/services/project_service.py` (catalog enrichment). Tests cross seams via `backend/tests/fakes.py`.

## Tech Stack
Python/FastAPI/pytest/uv (backend), React/Vite/Vitest (frontend), PowerShell/bash verify scripts, GitHub Actions CI.

## Schedule

| Day | Focus | Tasks | Est. | Deliverable |
|---|---|---:|---:|---|
| 1 | Closeout | T1-T4 | <2h | Unified seam + restored matrix + green gates |

## Global Constraints
- Constitution: Zero Client Secret Leakage, Backend as Gateway, CORS/TTL/Resilience, M1 scope discipline.
- TDD for code changes: failing test -> observe failure -> implement -> verify pass.
- Use Windows-safe commands: `cd backend; uv run python -m pytest tests -q`.
- No git commit/add/push/stash. No new deps (Option A).

## Review Focus
1. `is_mock` truthfulness on fixture-derived paths (deferred/missing repo count/failed scan) - tests `test_github_live.py`.
2. Background refresh lock/warm-cache behavior - tests `test_github_live.py`.
3. Catalog migration keeps response/fallback shape - tests `test_projects.py`.
4. Transport timeout/bad-JSON normalization - tests `test_github_transport.py`.

## Day 1 / Task 1 - Restore telemetry contract tests (TDD)
**Files:** Modify/Test `backend/tests/test_github_live.py`; Reuse `backend/tests/fakes.py`.
**Interfaces:**
- Consumes: `GitHubService(transport_factory=...)`, `get_overview(username, background_tasks=None)`, `get_calendar(username)`, `refresh_commits(username)`, `compute_total_commits(transport, username)`, `OverviewState`.
- Produces: deterministic assertions for deferred/live/fallback/lock/cache behavior.
**Steps**
- [ ] Add/restore failing tests for: deferred Sample telemetry then background promotion to Live telemetry; inline live when no background_tasks; no-token fallback; 401/403 upstream failure fallback; warm live cache makes no upstream call; warm Sample telemetry reschedules refresh; failed background scan keeps last-good Sample telemetry; concurrent refresh lock; fork skip + 409 empty repo counted as 0; calendar live + fallback + no-token.
- [ ] Run: `cd backend; uv run python -m pytest tests/test_github_live.py -q` (expect fail only where contract mismatched).
- [ ] Adjust service minimally only if a real contract regression is found.
- [ ] Re-run until pass.

## Day 1 / Task 2 - Migrate project_service to shared transport
**Files:** Modify `backend/app/services/project_service.py`; Test `backend/tests/test_projects.py`.
**Interfaces:**
- Consumes: `GitHubTransport` (`get`, `get_pages`/`get_repo_meta` as available), `settings`, cache helpers.
- Produces: same `ProjectsResponse`/project item shape, same snapshot/fixture fallback semantics.
**Steps**
- [ ] Add failing/updated tests asserting catalog fetch/enrichment uses transport seam (fake transport/client via `backend/tests/fakes.py`), keeps cache/fallback behavior.
- [ ] Run: `cd backend; uv run python -m pytest tests/test_projects.py -q` (expect fail).
- [ ] Implement adapter-only migration in `project_service.py`; remove direct `GITHUB_API`/`_headers()` usage.
- [ ] Re-run until pass.

## Day 1 / Task 3 - Guardrails baseline
**Files:** Verify/Modify as needed `AGENTS.md`, `frontend/package.json`, `frontend/scripts/check-syntax.mjs`, `.github/workflows/ci-cd.yml`, `scripts/verify.ps1`, `scripts/verify.sh`.
**Steps**
- [ ] Confirm no fake lint (`echo "No lint configured"`) remains.
- [ ] Confirm AGENTS §4 has Windows-safe backend test/startup commands.
- [ ] Confirm CI has backend compile/test + frontend lint/test/build.
- [ ] Run: `cd frontend; npm run lint`; `pwsh -NoProfile -File scripts/verify.ps1` (or equivalent). Fix only mismatches.

## Day 1 / Task 4 - Full verification
**Steps**
- [ ] `cd backend; uv run python -m pytest tests -q`
- [ ] `cd frontend; npm test -- --run`
- [ ] `cd frontend; npm run build`
- [ ] Record evidence in validation matrix.

**Definition of Done:** all acceptance criteria checked, tests green, no secrets, no commits.
