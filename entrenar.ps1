# Reproduce el entrenamiento completo en este equipo (sin GPS por API ni servicios externos):
# recupera respaldos, optimiza, entrena, genera el CSV de entrega y lo valida.
#   .\entrenar.ps1                        Completo (unos 30 minutos)
#   .\entrenar.ps1 -SinOptimizar          Reutiliza la optimizacion guardada
#   .\entrenar.ps1 -Minutos 10            Presupuesto de optimizacion
#   .\entrenar.ps1 -Etiquetas oficiales   Cuando exista estados_semanales
param(
    [double] $Minutos = 18,
    [switch] $SinOptimizar,
    [ValidateSet("derivadas", "oficiales")] [string] $Etiquetas = "derivadas"
)
. (Join-Path $PSScriptRoot "comun.ps1")
Initialize-Entorno
Invoke-Ml "recuperar" @("recuperar")
if (-not $SinOptimizar) {
    Invoke-Ml "optimizar" @("optimizar", "--etiquetas", $Etiquetas, "--minutos", "$Minutos", "--reiniciar")
}
Invoke-Ml "entrenar" @("entrenar", "--etiquetas", $Etiquetas)
if (Test-Path (Join-Path (Get-DataDir) "plantilla_predicciones.csv")) {
    Invoke-Ml "validar" @("validar-csv")
}
