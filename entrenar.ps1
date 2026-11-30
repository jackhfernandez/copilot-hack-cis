# Reproduce el entrenamiento completo en este equipo (sin GPS por API ni servicios externos):
# recupera respaldos, optimiza, entrena, genera el CSV de entrega y lo valida.
#   .\entrenar.ps1                        Completo (unos 30 minutos)
#   .\entrenar.ps1 -SinOptimizar          Reutiliza la optimizacion guardada
#   .\entrenar.ps1 -Minutos 10            Presupuesto de optimizacion
#   .\entrenar.ps1 -Etiquetas oficiales   Cuando exista estados_semanales
param(
    # Tiempo holgado: cada estudio termina por número de ensayos o estancamiento (reproducible).
    [double] $Minutos = 40,
    [switch] $SinOptimizar,
    # Carpeta alternativa de resultados (para comparar sin tocar los actuales).
    [string] $Salida = "",
    [ValidateSet("derivadas", "oficiales")] [string] $Etiquetas = "derivadas"
)
. (Join-Path $PSScriptRoot "comun.ps1")
Initialize-Entorno
Invoke-Ml "recuperar" @("recuperar")
$destino = @()
if ($Salida) { $destino = @("--salida", $Salida) }
if (-not $SinOptimizar) {
    Invoke-Ml "optimizar" (@("optimizar", "--etiquetas", $Etiquetas, "--minutos", "$Minutos", "--reiniciar") + $destino)
}
Invoke-Ml "entrenar" (@("entrenar", "--etiquetas", $Etiquetas) + $destino)
if (Test-Path (Join-Path (Get-DataDir) "plantilla_predicciones.csv")) {
    $archivo = @()
    if ($Salida) { $archivo = @("--archivo", (Join-Path $Salida "entrega\predicciones_millennium.csv")) }
    Invoke-Ml "validar" (@("validar-csv") + $archivo)
}
