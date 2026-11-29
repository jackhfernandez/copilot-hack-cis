# Estado (29 nov 2026)

## Hecho
Descargador GPS, pipeline, comparación de modelos, explicaciones, CSV, alertas, agente (reglas + Ollama), API, interfaz, `run.ps1`, `datos.ps1`, pruebas. Demo sintética funcionando.

## Bloqueado (requiere al equipo)
1. Datos reales sin procesar: ejecutar `.\datos.ps1 inspeccionar`, `descargar`, `entrenar` (ver README). Nada se ha probado contra la API ni el Excel reales.
2. `estados_semanales` y `evaluacion`: disponibilidad sin confirmar. Sin ellas, resultados provisionales (`--etiquetas derivadas`, corte único 2026-11-01).

Kaggle: notebook en `kaggle/` probado solo con datos sintéticos; falta ejecutarlo en Kaggle.

## Revisar con datos reales
- Que los códigos y columnas coincidan; formato real de `sensores`, `time_window` de la clave y tamaño de rango admitido.
- Cobertura GPS y calidad de variables en `salidas\metrics.json`; si el GPS no aporta, decirlo (el pipeline puede elegir solo pagos).
- Nombre oficial de la columna de probabilidad (`politica.json`).
- Aplicar el cambio de regla de negocio que anuncie la organización.

## Entrega (cierra 2 dic 4:00 p. m.)
Repositorio (rama `dnl_v1`), licencia MIT, video ≤ 1 min, PDF ≤ 7 láminas.
