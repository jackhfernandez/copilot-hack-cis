# Instala lo necesario y levanta Millennium Copilot.
#   .\run.ps1                 Demostracion con datos sinteticos
#   .\run.ps1 -Modo real      Datos de %USERPROFILE%\millennium-privado (solo localhost)
#   .\run.ps1 -IA auto        Usa el LLM local de Ollama si esta activo
param(
    [ValidateSet("demo", "real")] [string] $Modo = "demo",
    [ValidateSet("local", "auto", "ollama")] [string] $IA = "local",
    [switch] $Regenerar
)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$python = Join-Path $root "backend\.venv\Scripts\python.exe"

function Assert-Success([string] $step) {
    if ($LASTEXITCODE -ne 0) { throw "Fallo: $step" }
}

if (-not (Test-Path $python)) {
    Write-Host "Creando entorno de Python..."
    py -3 -m venv (Join-Path $root "backend\.venv"); Assert-Success "crear venv (instala Python 3.11+)"
    & $python -m pip install -q -e "$root\backend[dev]"; Assert-Success "instalar dependencias de Python"
}
if (-not (Test-Path (Join-Path $root "frontend\node_modules"))) {
    Write-Host "Instalando dependencias web..."
    npm.cmd --prefix "$root\frontend" ci --no-audit --no-fund; Assert-Success "npm ci"
}

$previousMode = $env:MILLENNIUM_API_MODE
$previousAI = $env:AI_PROVIDER
$backend = $null
Push-Location (Join-Path $root "backend")
try {
    $env:MILLENNIUM_API_MODE = if ($Modo -eq "real") { "http" } else { "mock" }
    $env:AI_PROVIDER = $IA
    if ($Modo -eq "demo" -and ($Regenerar -or -not (Test-Path "$root\artifacts\demo\scoring.json"))) {
        Write-Host "Entrenando la demostracion sintetica (1-2 minutos)..."
        & $python -W ignore -m ml.cli demo; Assert-Success "generar la demostracion"
    }
    if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
        throw "El puerto 8000 ya esta en uso. Cierra el servidor anterior."
    }
    $backend = Start-Process -FilePath $python -NoNewWindow -PassThru -WorkingDirectory "$root\backend" `
        -ArgumentList "-m", "uvicorn", "app.main:app", "--port", "8000", "--no-access-log"
    Write-Host "`nAbre http://localhost:5173  (Ctrl+C para detener)`n" -ForegroundColor Green
    npm.cmd --prefix "$root\frontend" run dev
}
finally {
    if ($backend -and -not $backend.HasExited) { taskkill.exe /PID $backend.Id /T /F | Out-Null }
    $env:MILLENNIUM_API_MODE = $previousMode
    $env:AI_PROVIDER = $previousAI
    Pop-Location
}
