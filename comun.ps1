# Funciones compartidas por los scripts del proyecto (se cargan con ". .\comun.ps1").
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$python = Join-Path $root "backend\.venv\Scripts\python.exe"
$env:PYTHONUTF8 = "1"
$env:OMP_NUM_THREADS = [string][Math]::Max(1, [Environment]::ProcessorCount / 2)

function Assert-Success([string] $step) {
    if ($LASTEXITCODE -ne 0) { throw "Fallo: $step" }
}

# Carpeta privada unica: MILLENNIUM_DATA_DIR o la primera "millennium-privado" en carpetas superiores.
function Get-DataDir {
    if ($env:MILLENNIUM_DATA_DIR) { return $env:MILLENNIUM_DATA_DIR }
    $folder = Split-Path $root -Parent
    while ($folder) {
        $candidate = Join-Path $folder "millennium-privado"
        if (Test-Path $candidate) { return $candidate }
        $folder = Split-Path $folder -Parent
    }
    return (Join-Path (Split-Path $root -Parent) "millennium-privado")
}

function Initialize-Entorno([switch] $Forzar) {
    $nuevo = -not (Test-Path $python)
    if ($nuevo) {
        Write-Host "Creando entorno de Python..."
        py -3 -m venv (Join-Path $root "backend\.venv"); Assert-Success "crear venv (instala Python 3.11+)"
    }
    $faltan = $true
    if (-not $nuevo) {
        & $python -c "import importlib.util as u, sys; sys.exit(any(u.find_spec(m) is None for m in ('fastapi','catboost','lightgbm','xgboost','optuna','shap','pytest')))"
        $faltan = $LASTEXITCODE -ne 0
    }
    if ($faltan -or $Forzar) {
        Write-Host "Instalando dependencias de Python..."
        & $python -m pip install -q -e "$root\backend[dev]"; Assert-Success "instalar dependencias de Python"
    }
    if ($Forzar -or -not (Test-Path (Join-Path $root "frontend\node_modules"))) {
        Write-Host "Instalando dependencias web..."
        npm.cmd --prefix "$root\frontend" ci --no-audit --no-fund; Assert-Success "npm ci"
    }
}

# Ejecuta un comando de ml.cli guardando un log en la carpeta privada.
function Invoke-Ml([string] $nombre, [string[]] $argumentos) {
    $logs = Join-Path (Get-DataDir) "logs"
    New-Item -ItemType Directory -Force $logs | Out-Null
    $log = Join-Path $logs ("{0}_{1}.log" -f (Get-Date -Format "yyyyMMdd_HHmmss"), $nombre)
    $env:MILLENNIUM_DATA_DIR = Get-DataDir
    Push-Location (Join-Path $root "backend")
    try {
        # Tee-Object conserva la salida en pantalla y en el log.
        & $python -W ignore -u -m ml.cli @argumentos | Tee-Object -FilePath $log
        Assert-Success "$nombre (ver $log)"
    }
    finally { Pop-Location }
}
