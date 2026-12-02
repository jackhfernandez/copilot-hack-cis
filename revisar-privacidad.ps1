# Comprueba que Git no rastree datos privados, resultados, modelos ni claves.
$ErrorActionPreference = "Stop"
Push-Location $PSScriptRoot
try {
    $rastreados = git ls-files --cached --others --exclude-standard
    # Unicos datos reales autorizados: los dos CSV oficiales de predicciones.
    $permitidos = "predicciones/predicciones_contrato.csv", "predicciones/predicciones_cuota.csv"
    $oficiales = $rastreados | Where-Object { $permitidos -contains $_ }
    $rastreados = $rastreados | Where-Object { $permitidos -notcontains $_ }
    $prohibidos = $rastreados | Where-Object {
        $_ -match "\.(xlsx|xlsm|xls|csv|parquet|joblib|pkl|cbm|onnx|zip|gz|pem|key)$" -or
        $_ -match "(^|/)\.env$" -or
        $_ -match "(scoring|metrics|quality|revisiones|optimizacion)\.json$"
    }
    # Codigos de contrato o de unidad reales dentro de archivos de texto.
    $codigos = git grep -I -l --untracked -E "CLI[0-9]{5}|[A-Z]{6}[0-9]{4}" -- . ":(exclude)frontend/package-lock.json" ":(exclude)kaggle/*.ipynb" ":(exclude)backend/tests" ":(exclude)predicciones/*.csv"
    # Claves con valor asignado.
    $claves = git grep -I -l --untracked -E "MILLENNIUM_API_KEY[ ]*=[ ]*['""]?[A-Za-z0-9_-]{12,}" -- . ":(exclude)backend/tests"
    $problemas = @()
    if ($prohibidos) { $problemas += "Archivos no permitidos: $($prohibidos -join ', ')" }
    if ($codigos) { $problemas += "Posibles codigos reales en: $($codigos -join ', ')" }
    if ($claves) { $problemas += "Posibles claves en: $($claves -join ', ')" }
    if ($problemas) {
        $problemas | ForEach-Object { Write-Host $_ -ForegroundColor Red }
        exit 1
    }
    Write-Host "Privacidad: sin datos, resultados, modelos ni claves en archivos publicables."
    Write-Host "Datos reales autorizados presentes: $($oficiales.Count) de 2 CSV de predicciones."
    exit 0
}
finally { Pop-Location }
