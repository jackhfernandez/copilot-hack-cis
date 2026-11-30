# Progreso (30 nov 2026, segunda fase)

Sin datos confidenciales: las cifras viven en la carpeta privada.

## Hecho

- Segunda ronda experimental en desarrollo (segmentos, ranking, anomalías GPS, interacciones, búsqueda de hiperparámetros): ninguna aceptada; el modelo no cambió. Etiqueta local `estable-v1` y copia de salidas en `respaldo_estable_v1`.
- Nuevas predicciones (un contrato y masiva) con vista previa, confirmación, exportación y lotes aislados.
- Plan de cobranza por capacidad, informe ejecutivo, denominador del 20% configurable.
- Agente: 18 herramientas, límites, verificación de cifras, evaluación de modelos locales.
- Interfaz revisada en escritorio y móvil.

## Verificado

- `.\pruebas.ps1` (backend, estilo, web y privacidad) y `entregables\e2e.py` (navegador, 20 flujos).
- `.\entrenar.ps1` completo reproduce el CSV entregado sin diferencias.
- La inferencia sobre la cartera real reproduce los puntajes del entrenamiento.

## Estado del modelo

- `optuna_catboost_pagos` (solo pagos). GPS sin mejora consistente.
- Etiquetas **derivadas** y evaluación según plantilla: **provisional**.

## Comandos

- Demo: `.\run.ps1` · real: `.\run.ps1 -Modo real` · modelo local: `.\run.ps1 -IA auto`
- Reproducir: `.\entrenar.ps1`

## Bloqueos reales

1. `estados_semanales` y tabla `evaluacion` oficiales.
2. Probabilidad de contratos ya en mora, nombres de columnas y denominador del 20%.
3. Cambio de regla de negocio anunciado.
4. Publicar los commits nuevos (requiere autorización) antes del 2 dic, 4:00 p. m.
