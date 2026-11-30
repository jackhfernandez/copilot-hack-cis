# Instala lo necesario y levanta Millennium Copilot.
#   .\run.ps1                 Demostracion con datos sinteticos
#   .\run.ps1 -Modo real      Datos de MILLENNIUM_DATA_DIR (solo localhost)
#   .\run.ps1 -IA auto        Usa el LLM local de Ollama si esta activo
param(
    [ValidateSet("demo", "real")] [string] $Modo = "demo",
    [ValidateSet("local", "auto", "ollama")] [string] $IA = "local",
    [switch] $Regenerar
)
. (Join-Path $PSScriptRoot "comun.ps1")
Initialize-Entorno
if ($Modo -eq "real") {
    $env:MILLENNIUM_DATA_DIR = Get-DataDir
    if (-not (Test-Path (Join-Path $env:MILLENNIUM_DATA_DIR "salidas\scoring.json"))) {
        throw "Aun no hay resultados reales. Ejecuta primero .\entrenar.ps1"
    }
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
