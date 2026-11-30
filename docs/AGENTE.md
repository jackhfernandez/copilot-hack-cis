# Agente de cobranza

## Dos motores, siempre identificados

| Motor | Quién decide y redacta | Cuándo |
| --- | --- | --- |
| **Reglas** (por defecto) | Planificador determinista: interpreta la consulta, encadena herramientas y redacta con plantillas | Inmediato, sin dependencias |
| **Modelo local** (Ollama, `qwen3:1.7b`) | El modelo elige las herramientas y redacta | Opcional: `.\run.ps1 -IA auto` o selector «LLM local» |

Cada respuesta muestra qué motor respondió, la traza de herramientas, la evidencia y las limitaciones. Si el modelo no responde, no consulta herramientas, propone algo prohibido o escribe cifras que no salen de las herramientas, se descarta y responden las reglas, indicando el motivo.

Siempre se resuelven por reglas, sin llamar al modelo: sanciones, datos personales o ubicaciones, referencias ambiguas («ese cliente» sin contrato) y preguntas fuera de alcance.

## Herramientas (18, todas de solo lectura)

`resumen_cartera`, `listar_prioridades`, `perfil_contrato`, `historial_pagos`, `actividad_gps`, `explicar_riesgo`, `accion_recomendada`, `politica_cobranza`, `rendimiento_modelo`, `simular_impacto`, `tendencia_cartera`, `resultado_priorizacion`, `limitaciones_prediccion`, `plan_cobranza`, `comparar_contratos`, `comparar_escenarios`, `datos_insuficientes`, `informe_ejecutivo`.

## Evaluación

```powershell
cd backend; .venv\Scripts\python.exe -m app.agent.evaluate --modelos qwen3:1.7b
```

16 casos sobre la demo sintética (30 nov 2026, CPU de laptop sin GPU, 8 hilos):

| Motor | Herramientas correctas | Redactó el modelo (de 11 posibles) | Mediana |
| --- | --- | --- | --- |
| Reglas | 16/16 | — | < 0,1 s |
| `qwen2.5:3b` | 16/16 con respaldo | 8 | 17 s |
| `qwen3:1.7b` | 16/16 con respaldo | 10 | 14 s |

Lectura honesta:

- Las reglas se escribieron conociendo estos casos: 16/16 mide que funcionan, no que entiendan cualquier frase.
- Cuando el modelo no sirvió, la columna «correctas» cuenta lo que respondió el respaldo.
- Los modelos pequeños **interpretan mal a veces** cifras correctas (por ejemplo, describir una subida de la mora como una mejora). La verificación comprueba que las cifras existan, no que la frase sea cierta. Por eso el motor por defecto son las reglas y la evidencia queda a la vista.
- No se probaron modelos mayores: no caben con holgura en la memoria disponible.
