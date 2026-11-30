# Progreso (30 nov 2026)

Sin datos confidenciales: las cifras viven en la carpeta privada.

## Fases completadas

- Recuperación e integridad: respaldos extraídos sin sobrescribir; contratos, unidades y plantilla cuadran. Sin usar la API.
- Entrenamiento local, variables nuevas, Optuna, validación temporal, ablación, intervalos, calibración.
- CSV según plantilla (validado), ranking, alertas, explicaciones, agente, web, scripts, documentación, video y PDF.

## Estado funcional

- Pruebas: backend, lint, tipos y build en verde (`.\pruebas.ps1`).
- Modelo operativo: CatBoost optimizado, **solo pagos** (`optuna_catboost_pagos`). El GPS no mostró mejora consistente.
- Etiquetas **derivadas** y evaluación según plantilla: resultados **provisionales**.

## Comandos

- Iniciar demo: `.\run.ps1` · real: `.\run.ps1 -Modo real`
- Reproducir: `.\entrenar.ps1`

## Bloqueos reales (requieren al equipo o a Millennium)

1. `estados_semanales` y tabla `evaluacion` oficiales.
2. Probabilidad esperada para contratos ya en 7+ días y nombre de las columnas.
3. Cambio de regla de negocio anunciado por la organización.
4. Publicar la rama antes del 2 de diciembre, 4:00 p. m. (no se ha hecho push).

## Próximas acciones

Seguir `entregables/CHECKLIST.md`.
