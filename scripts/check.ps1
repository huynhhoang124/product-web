$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Push-Location $repo
try {
    docker run --rm --mount "type=bind,source=$repo,target=/src" -w /src python:3.12-slim sh -c 'pip install --quiet ruff==0.8.4 && ruff check app tests'
    if ($LASTEXITCODE -ne 0) { throw 'Ruff failed' }
    python tests/test_integration.py
    if ($LASTEXITCODE -ne 0) { throw 'Integration tests failed' }
}
finally {
    Pop-Location
}
