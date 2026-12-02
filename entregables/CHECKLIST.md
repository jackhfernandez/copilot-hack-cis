# Checklist de entrega · cierra el miércoles 2 de diciembre, 4:00 p. m. (Lima)

Los commits fuera de plazo no valen. Se entrega en la página «Mi equipo». Cada respuesta indica su evidencia; lo que depende del panel de la hackatón se marca **[PANEL]**.

## Preguntas y respuestas

| Pregunta | Respuesta y evidencia |
| --- | --- |
| ¿Hay dos archivos de predicciones oficiales? | Sí: `predicciones/predicciones_contrato.csv` (492) y `predicciones/predicciones_cuota.csv` (702). `.\datos.ps1 entregar` los valida frente a las plantillas (columnas, orden, ids, fechas, duplicados, vacíos, [0, 1]) antes de copiarlos. |
| ¿Son reproducibles? | Cuota: `.\datos.ps1 cuotas` reentrenado produce el mismo archivo (mismo SHA-256, verificado el 2 dic). Contrato: `.\entrenar.ps1` (≈30 min); su reproducción exacta se verificó el 30 nov y el código no cambió desde entonces; hoy no se volvió a ejecutar completo. |
| ¿Se respeta el corte temporal? | Contrato: solo datos hasta el 1 nov, sin la semana GPS adicional (carpeta aparte). Cuota: pagos hasta el corte y GPS estrictamente anterior al vencimiento (máx. corte + 7). `backend/tests/test_cuotas.py` lo comprueba; una de esas pruebas detectó y corrigió un cruce entre filas. |
| ¿Se aplicó la nueva regla de exclusión? | Sí. Con la plantilla oficial reproduce exactamente a los 351 clientes. Es distinta del tratamiento de «Refinanciada» como etiqueta (se omite, no cuenta como impaga). No se quitó ninguna fila de la plantilla. |
| ¿Qué dice el diccionario sobre «Días de atraso (hasta completar)»? | Fecha en que se completó menos fecha esperada, negativo = pagó antes. Se usa para etiquetar cuotas maduras; «No aplica» = sin completar. |
| ¿Se evita usar `se_cobro_mora`, `ignition`, `totaldistance`? | Sí (no se usan). Unidades: `distance` en km; odómetro leído con su unidad. |
| ¿Ausencia de señal ≠ inactividad? | Faltante con cobertura propia; nunca 0 km. Visible en la interfaz. |
| ¿La evidencia mostrada existía en la fecha de contacto? | Sí: la evidencia GPS usa días anteriores al corte y `disponible_desde ≤ contactar_el` (`test_cuotas_api.py`). |
| ¿Hay impacto económico sustentado? | Simulación explícita (vista Impacto): mismas llamadas, escenarios, sensibilidad y piloto. No es ahorro comprobado. |
| ¿Hay acciones de cobranza con revisión humana? | Sí: cada alerta/plan marca `requires_human_review`; la decisión se registra; no hay sanciones ni bloqueos. |
| ¿El GPS mejora la predicción por cuota? | No de forma concluyente: el intervalo bootstrap de la mejora incluye el cero (ver `cuotas_metrics.json`, carpeta privada). El pipeline solo usa GPS si la mejora es concluyente medida con los cortes de desarrollo (no con la prueba); si no, lo usa como contexto de la alerta. |
| ¿Las métricas son oficiales? | No. Etiquetas derivadas del Excel y validación histórica: **provisional**. La evaluación oficial la calcula Millennium. |
| ¿Hay licencia MIT? | Sí (`LICENSE`). |
| ¿Hay datos privados en el repositorio? | Solo los dos CSV oficiales. `.\revisar-privacidad.ps1` lo comprueba (sin Excel, GPS, modelos, claves ni resultados). |

## Antes de enviar

- [x] Plantillas inspeccionadas (492 contratos; 702 cuotas / 351 clientes; vencimientos 2–15 nov).
- [x] Ambos CSV generados y validados (`.\datos.ps1 entregar`).
- [x] Pruebas anti-fuga y de población en verde (`.\pruebas.ps1`).
- [ ] **[PANEL]** Confirmar en «Mi equipo» la URL del repositorio y la rama que se evalúa. Verificado el 2 dic: la versión definitiva (V3) está en `dnl_v1`; `main` conserva la versión estable `f40843d` hasta que el equipo decida integrarla. Confirmar cuál revisa el jurado.
- [ ] **[PANEL]** Usuario de GitHub del jurado (cuando se anuncie) para darle lectura si el repositorio es privado.
- [ ] **[PANEL]** ¿Hay respuesta oficial sobre el GPS de la semana adicional? Si cambia el criterio, ajustar `gps_cutoff` en `backend/ml/installments.py`.
- [ ] **[PANEL]** Estados semanales / evaluación oficiales (si se publican): `.\entrenar.ps1 -Etiquetas oficiales`.
- [ ] Revisar el PDF (≤ 7 láminas) y ver el video completo (≤ 60 s) antes de subirlos.

## Archivos

| Entregable | Ubicación | ¿Va a GitHub? |
| --- | --- | --- |
| Repositorio con licencia MIT | rama `dnl_v1` | Sí |
| CSV oficiales | `predicciones/` | **Sí, solo estos dos** |
| Video ≤ 60 s | `MILLENNIUM_DATA_DIR\entregables\demo_millennium_copilot.mp4` | No (se sube a «Mi equipo») |
| Láminas PDF ≤ 7 | `MILLENNIUM_DATA_DIR\entregables\millennium_copilot.pdf` | No (se sube a «Mi equipo») |
| Pitch, preguntas y autoevaluación | `MILLENNIUM_DATA_DIR\entregables\*.md` | No (contienen cifras) |
| Ranking, alertas, planes | `MILLENNIUM_DATA_DIR\salidas` | **Nunca** |
| Demo pública | `.\run.ps1` (datos sintéticos) | Sí |

## Gran Final (sábado 5)

- [ ] Asistencia mínima según el tamaño del equipo.
- [ ] Ensayar el pitch (≤ 4 min) y las preguntas (≤ 2 min).
- [ ] Equipo con la demo sintética ya generada y sin depender de internet.
