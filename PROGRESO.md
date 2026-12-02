# Progreso (2 dic 2026, día de la entrega)

Sin datos confidenciales: las cifras viven en la carpeta privada.

## Nueva regla oficial (30 nov): contrato y cuota

- **Entregable 1** `predicciones/predicciones_contrato.csv` (492): modelo anterior sin cambios; solo información hasta el 1 de noviembre. Validado frente a la plantilla.
- **Entregable 2** `predicciones/predicciones_cuota.csv` (702 cuotas, 351 clientes): módulo nuevo `ml/installments.py` + `ml/cuotas.py`. Metodología y límites: [docs/CUOTAS.md](docs/CUOTAS.md).
- La regla de exclusión de mora de Millennium (cuota con vencimiento hasta 7 días antes del corte sin completar, refinanciadas incluidas) reproduce **exactamente** los 351 clientes de la plantilla. Se distingue de las refinanciadas como etiqueta (se omiten, no cuentan como impagas).
- GPS por cuota: estrictamente anterior al vencimiento y hasta corte + 7 días. Descarga incremental de 1–8 nov (`.\datos.ps1 semana2`) en carpeta aparte, sin repetir septiembre ni octubre.
- Prueba anti-fuga que detectó y corrigió un cruce entre filas (mediana de flota con GPS posterior al vencimiento).
- Producto: vista **Cuotas y calendario**, plan por capacidad y exportación; el agente tiene `cuotas_prioritarias` y `plan_cuotas`.
- Entrega: `.\datos.ps1 entregar` valida ambos CSV y los copia a `predicciones\`.

## Hallazgos del modelo por cuota

Resultados numéricos (provisionales, etiquetas derivadas del Excel) en `MILLENNIUM_DATA_DIR\salidas\cuotas\cuotas_metrics.json`. Experimento descartado: entrenar con cortes diarios (7× más filas) no mejoró la validación. El aporte del GPS es inconcluyente (intervalo bootstrap incluye cero).

## Auditoría independiente (2 dic, tarde)

- Corregido: la decisión de usar GPS dependía de los cortes de prueba; ahora usa solo desarrollo. Criterio de selección con Recall@20% primero y AP/Brier como desempate. Modelo y CSV por cuota sin cambios (mismo hash).
- Experimentos (ranking, ensamble, modelo por semana): sin mejora sólida; se conserva el modelo estable. Detalle en docs/CUOTAS.md.
- Plan de cobranza: una gestión por cliente, calendario con tope diario, nunca antes del corte. Agente: 20 herramientas (el PDF decía 18).

## V3 (2 dic)

- Evidencia GPS y fechas de contacto coherentes: nada posterior al contacto.
- Experimentos: un empate en desarrollo ya no reemplaza al modelo estable; sin Brier ficticio.
- Agente: corrige premisas falsas, rechaza claves e inyección, no envía ni aprueba, atiende capacidad diaria y clientes con varias cuotas.
- Impacto por cuota: tradicional frente a plan por cliente, escenarios, sensibilidad y piloto (supuestos editables).

## Comandos

- Demo: `.\run.ps1` · real: `.\run.ps1 -Modo real` · pruebas: `.\pruebas.ps1`
- Reproducir: `.\entrenar.ps1` (contrato) y `.\datos.ps1 cuotas` (cuota); reproducibilidad del CSV por cuota verificada (mismo hash tras reentrenar).

## Pendiente

1. Estados semanales y evaluación oficiales; respuesta a la consulta sobre el GPS de la semana adicional.
2. Si la descarga de la semana adicional no termina, la entrega por cuota usa solo pagos (el pipeline lo decide solo).
3. Entrega oficial en «Mi equipo» antes del 2 dic, 4:00 p. m. (Lima).
