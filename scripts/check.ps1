$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Push-Location $repo
try {
    python -m ruff check .
    if ($LASTEXITCODE -ne 0) { throw 'Ruff failed' }
    python -m pytest --cov=app --cov-report=term-missing --cov-fail-under=70
    if ($LASTEXITCODE -ne 0) { throw 'Integration tests failed' }
}
finally {
    Pop-Location
}
