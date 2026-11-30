# Prepara el entorno (Python y web) y recupera los agregados GPS del respaldo, sin API.
#   .\preparar.ps1             Solo lo que falte
#   .\preparar.ps1 -Forzar     Reinstala dependencias
param([switch] $Forzar)
. (Join-Path $PSScriptRoot "comun.ps1")
Initialize-Entorno -Forzar:$Forzar
if (Test-Path (Get-DataDir)) {
    Invoke-Ml "recuperar" @("recuperar")
}
else {
    Write-Host "Sin carpeta privada: solo estara disponible la demostracion sintetica."
}
