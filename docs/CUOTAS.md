# Predicción por cuota (regla oficial del 30 de noviembre)

Cobranzas gestiona cuotas con fecha de vencimiento. Este módulo puntúa **cada cuota** que vence entre el 2 y el 15 de noviembre. Código: `backend/ml/installments.py` (datos y evaluación) y `backend/ml/cuotas.py` (entrega).

## Definiciones

| Concepto | Regla aplicada |
| --- | --- |
| Población | Contratos **sin** cuotas con vencimiento hasta `corte − 7 días` que sigan sin completar al corte (se incluyen las marcadas «Refinanciada»). Con la plantilla oficial reproduce exactamente a los 351 clientes. |
| Pagos conocidos | Hasta el corte **inclusive**: el Excel incluye el propio 1 de noviembre. |
| Etiqueta (1 = atrasada) | Pagada con 7 o más días de atraso, o impaga cuando ya pasaron 7 días del vencimiento. |
| Cuota refinanciada | Es una regla de **exclusión de población**. Como etiqueta no se trata como impaga: se omite. |
| Madurez | Solo se entrena con cuotas con vencimiento hasta `último dato − 7 días`; el resto aún no se puede etiquetar sin sesgo. |
| GPS permitido | Estrictamente anterior al vencimiento de la cuota y como máximo hasta `corte + 7 días` (2 nov → hasta el 1; 4 nov → hasta el 3; 8 nov → hasta el 7; 15 nov → hasta el 8). Criterio conservador a la espera de una aclaración oficial. |
| Ausencia de señal | Faltante con su propia cobertura; nunca 0 km ni inactividad. |

El entregable por contrato **no** usa GPS posterior al 1 de noviembre: la semana adicional vive en una carpeta aparte (`gps_semana2`) y solo la lee el módulo por cuota.

## Validación

- Cortes semanales (domingos); cada fila es una cuota que vence 1–14 días después del corte.
- Para predecir un corte se entrena solo con filas de cortes anteriores cuya etiqueta ya era definitiva en ese corte (vencimiento ≤ corte − 7).
- Selección con los cortes de desarrollo; los cortes de prueba se informan aparte. Los mismos modelos, filas y métrica en todas las comparaciones.
- Métricas: Recall@20% (suma de aciertos entre suma de atrasos, 20% de las filas de cada corte), Precision@20%, Lift@20%, PR-AUC, Brier, intervalo bootstrap 95% por contrato del aporte del GPS.
- Referencias: regla tradicional (atraso vigente y recurrencia) y mismo modelo sin GPS.

Las etiquetas se reconstruyen desde el Excel: **la validación es provisional y no equivale a la evaluación oficial**. Pruebas automáticas: `backend/tests/test_cuotas.py` (sin fuga temporal, purga, población, madurez, validación del CSV).

## Reproducir

```powershell
.\datos.ps1 semana2            # GPS 1-8 nov de los clientes de la plantilla (incremental, reanudable)
.\datos.ps1 cuotas             # modelo por cuota y predicciones_cuota.csv (usa GPS nuevo si está completo)
.\datos.ps1 cuotas --solo-pagos
.\datos.ps1 entregar           # valida ambos CSV y los copia a predicciones\
```

El CSV por contrato se reproduce con `.\entrenar.ps1`.

## Limitaciones

- No hay monto de cuota en el Excel: no se puede ponderar por valor.
- Pocas semanas con GPS y etiquetas maduras: los intervalos son anchos y el aporte del GPS no es concluyente.
- Las cuotas refinanciadas dentro del periodo a predecir no se pueden etiquetar de forma oficial; si Millennium las cuenta como impagas, el Recall oficial puede diferir.

## Revisión de auditoría y experimentos del 2 de diciembre

- **Selección sin la prueba.** La decisión de usar GPS y la elección del modelo usan solo los cortes de desarrollo (`selection_key` en `ml/cuotas.py`: primero Recall@20%, con empate técnico de 0,5 pp; luego Average Precision y Brier). Antes, el intervalo del GPS se calculaba con desarrollo y prueba; se corrigió y hay una prueba de regresión. Los cortes de prueba ya habían sido examinados: no son una evaluación independiente.
- **Resultado de la corrección:** el modelo y el CSV por cuota no cambiaron (mismo SHA-256).
- **Experimentos dirigidos** (`ml/cuota_experiments.py`, mismas filas, cortes y purga): CatBoostRanker (YetiRank agrupado por corte), ensamble de rangos regresión logística + CatBoost (pesos 0,25/0,5/0,75 elegidos solo con desarrollo) y regresión logística por semana de horizonte. Ninguno superó de forma sólida al modelo estable en desarrollo; CatBoost solo mostró mejor resultado en cortes de prueba ya examinados y peor en desarrollo, por lo que no se adoptó. Se conserva el modelo estable.
- **Plan de cobranza:** una gestión por cliente (sus dos cuotas se agrupan), agendada 3 días antes del primer vencimiento sin ir antes del corte ni al día del vencimiento, con tope diario opcional. En datos sintéticos, con las mismas llamadas, cubre más atrasos esperados que ordenar cuota por cuota. Es una estimación del modelo: no demuestra atrasos evitados.

## V3

- La evidencia GPS mostrada usa solo días anteriores al corte; `disponible_desde` impide agendar antes de que exista la información del puntaje.
- `/api/cuotas/impacto` simula, con las mismas llamadas, cobranza por atraso y vencimiento, riesgo por cuota y plan por cliente; añade escenarios, sensibilidad y escala. La cobertura es esperada (probabilidades del modelo) y el dinero usa supuestos editables.
