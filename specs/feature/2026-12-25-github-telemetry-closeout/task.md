# Day 1 Execution Brief: GitHub Telemetry Closeout & Guardrails

- **Feature Folder:** `specs/feature/2026-12-25-github-telemetry-closeout/`
- **Assignee:** coding agent (with developer approval)
- **Role:** Lead Software Architect / Quality Gatekeeper
- **Time Budget:** <2 hours hard cap
- **Governing Documents:** [`specs/constitution.md`](../../constitution.md), [`AGENTS.md`](../../../AGENTS.md), [`specification.md`](./specification.md), [`plan.md`](./plan.md), [`implementation.md`](./implementation.md), [`validation.md`](./validation.md)

## Lead Architect's Note
This is closeout, not a rewrite. Preserve the deepened telemetry invariants and user-facing contracts. The main risk is "green but wrong" - a fixture-derived value reported as live, or a migrated catalog seam subtly changing fallback shape. Every change is test-first or verified by an existing deterministic test.

## Task 1 - Restore telemetry matrix
**Objective:** Bring `test_github_live.py` back to full deepened contract coverage.
**Architectural Invariants & Constraints:** no private helper monkeypatching; use `FakeClient/FakeResponse`; any fixture-derived value => `is_mock:true`; no 500 fallbacks.
**Files to Create/Modify:** `backend/tests/test_github_live.py` (modify), reuse `backend/tests/fakes.py`.
**Specification & Interface Requirements:** exercise `GitHubService.get_overview/get_calendar/refresh_commits/compute_total_commits` via transport factory seam.
**Edge Cases You Must Cover**
- [ ] no token => fixture Sample telemetry
- [ ] deferred response (background_tasks) returns fallback commits + `is_mock:true`, then refresh promotes to live
- [ ] inline (no background_tasks) computes live commits
- [ ] 401/403 upstream => Sample telemetry 200
- [ ] warm live cache => no upstream call
- [ ] warm Sample telemetry + background_tasks => schedules refresh
- [ ] failed background scan => keeps last-good Sample telemetry / no false live
- [ ] refresh lock prevents concurrent duplicate refresh
- [ ] fork skipped; 409 empty repo counted as 0
- [ ] calendar live maps contribution levels; calendar fallback/no-token
**Step-by-Step Execution Plan**
- Run: `cd backend; uv run python -m pytest tests/test_github_live.py -q` (red if missing). Implement/fix minimally. Re-run (green).

## Task 2 - Migrate project_service seam
**Objective:** One GitHub module.
**Architectural Invariants & Constraints:** no direct `httpx` GitHub URL/header logic in `project_service.py`; preserve response/fallback shape.
**Files to Create/Modify:** `backend/app/services/project_service.py`, `backend/tests/test_projects.py`.
**Edge Cases You Must Cover**
- [ ] enrichment uses transport/meta defaults on failure
- [ ] cache hit avoids refetch
- [ ] upstream failure => snapshot/fixture fallback
- [ ] no secret/header duplication outside transport
**Step-by-Step Execution Plan**
- Run: `cd backend; uv run python -m pytest tests/test_projects.py -q` (red after seam assertions). Migrate. Re-run.

## Task 3 - Guardrails baseline
**Objective:** Real gates, documented commands.
**Files to Create/Modify:** verify `AGENTS.md`, `frontend/package.json`, `frontend/scripts/check-syntax.mjs`, `.github/workflows/ci-cd.yml`, `scripts/verify.ps1`, `scripts/verify.sh`.
**Step-by-Step Execution Plan**
- Run: `cd frontend; npm run lint` (pass). Run: `pwsh -NoProfile -File scripts/verify.ps1` (pass).

## Task 4 - Full verification
- Run: `cd backend; uv run python -m pytest tests -q`
- Run: `cd frontend; npm test -- --run`
- Run: `cd frontend; npm run build`

## Day 1 Definition of Done
- Tests green (backend full suite, frontend tests, build, lint).
- `project_service.py` uses shared transport; no private header helper dependency.
- `is_mock` invariant holds for fixture-derived values.
- AGENTS/CI/verify scripts aligned.
- No secrets, no DB/auth/3D scope creep, no git commit.
