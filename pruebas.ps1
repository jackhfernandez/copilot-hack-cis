# Pruebas completas: estilo, backend (ML, API, agente, CSV, fuga temporal) y frontend.
. (Join-Path $PSScriptRoot "comun.ps1")
Initialize-Entorno
Push-Location (Join-Path $root "backend")
try {
    & $python -m ruff check . ..\entregables; Assert-Success "ruff"
    & $python -m pytest -q -p no:warnings; Assert-Success "pytest"
}
finally { Pop-Location }
foreach ($paso in "lint", "typecheck", "build") {
    npm.cmd --prefix "$root\frontend" run $paso; Assert-Success "frontend $paso"
}
& (Join-Path $root "revisar-privacidad.ps1")
Assert-Success "privacidad"
Write-Host "`nTodas las pruebas pasaron." -ForegroundColor Green
