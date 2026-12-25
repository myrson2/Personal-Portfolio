#!/usr/bin/env bash
set -euo pipefail

echo "==> Backend tests"
(
  cd backend
  uv run python -m pytest tests -q
)

echo "==> Frontend tests"
(
  cd frontend
  npm test -- --run
)

echo "==> Frontend build"
(
  cd frontend
  npm run build
)

echo "All checks passed."
