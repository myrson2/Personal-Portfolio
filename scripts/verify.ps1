$ErrorActionPreference = "Stop"

Write-Host "==> Backend tests"
Push-Location backend
try {
  uv run python -m pytest tests -q
} finally {
  Pop-Location
}

Write-Host "==> Frontend tests"
Push-Location frontend
try {
  npm test -- --run
} finally {
  Pop-Location
}

Write-Host "==> Frontend build"
Push-Location frontend
try {
  npm run build
} finally {
  Pop-Location
}

Write-Host "All checks passed."
