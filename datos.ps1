# Procesa los datos reales EN ESTE EQUIPO. Ejecutalo tu; no envia datos a terceros.
#   .\datos.ps1 inspeccionar                      Solo esquemas y disponibilidad
#   .\datos.ps1 descargar --limite-contratos 3    Prueba corta de la API
#   .\datos.ps1 descargar                         Descarga incremental completa
#   .\datos.ps1 entrenar                          Requiere estados_semanales oficial
#   .\datos.ps1 entrenar --etiquetas derivadas    Provisional, marcado como no oficial
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$python = Join-Path $root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Ejecuta primero .\run.ps1 para instalar las dependencias." }
if ($args.Count -eq 0 -or $args[0] -notin "inspeccionar", "recuperar", "descargar", "optimizar", "entrenar", "validar-csv", "cuotas", "semana2", "entregar") {
    throw "Uso: .\datos.ps1 inspeccionar | recuperar | optimizar | entrenar | cuotas | entregar | validar-csv | semana2 | descargar  [opciones]"
}
if (-not $env:MILLENNIUM_DATA_DIR) { . (Join-Path $root "comun.ps1"); $env:MILLENNIUM_DATA_DIR = Get-DataDir }
Push-Location (Join-Path $root "backend")
try {
    & $python -W ignore -m ml.cli @args
    $code = $LASTEXITCODE
}
finally { Pop-Location }
exit $code
