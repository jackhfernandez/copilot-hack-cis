# Arquitectura

Todo corre en un equipo Windows. No hay servicios cloud ni APIs de pago; la API de Millennium solo se usa si alguien pide descargar GPS.

```mermaid
flowchart LR
  subgraph Privado["Carpeta privada (MILLENNIUM_DATA_DIR, fuera de Git)"]
    X[Excel de cuotas y pagos]
    G[Agregados GPS diarios]
    P[Plantilla de predicciones]
    O[salidas: modelo, métricas, CSV, alertas, revisiones]
  end

  subgraph ML["backend/ml"]
    D[data: limpieza y estados] --> F[features: variables al corte]
    F --> V[train + validation: validación temporal, ablación, intervalos]
    OP[optimize: Optuna en desarrollo] --> V
    V --> PR[pipeline: modelo, explicaciones, política, entrega]
    PR --> S[scoring: fichas]
    NF[archivos o formulario nuevos] --> IN[inference: validar y construir las mismas variables] --> S
  end

  subgraph APP["backend/app (FastAPI, solo localhost)"]
    C[cartera, plan e impacto] --> A[agente: 18 herramientas de solo lectura]
    B[lotes aislados: vista previa, confirmar, volver] --> C
    A -. opcional .-> L[LLM local Ollama]
  end

  W[frontend React: resumen, bandeja, ficha, plan, nuevas predicciones, agente, rendimiento, impacto]
  H((Gestor de cobranzas))

  X --> D
  G --> F
  P --> PR
  PR --> M[modelo.joblib] --> IN
  IN --> B
  PR --> O --> C
  C <--> W
  A <--> W
  H <--> W
  H -- aprueba, ajusta o descarta --> C
```

## Flujo de una alerta

1. `features` calcula, para cada contrato, variables con hechos **anteriores** al corte.
2. El modelo estima la probabilidad de llegar a 7+ días de atraso en 14 días.
3. SHAP (u oclusión para modelos combinados) traduce los factores a frases de cobranza.
4. `policy` elige una gestión desde `backend/config/politica.json`; siempre requiere revisión humana.
5. La API sirve el ranking; el agente consulta las mismas herramientas y cita la evidencia.
6. La persona registra su decisión; el sistema no contacta ni sanciona a nadie.

## Componentes y licencias

| Componente | Uso | Licencia |
| --- | --- | --- |
| FastAPI, Pydantic | API | MIT |
| Uvicorn, HTTPX | servidor y cliente | BSD-3 |
| scikit-learn, pandas, NumPy, joblib | datos y modelos | BSD-3 |
| CatBoost | modelo | Apache-2.0 |
| LightGBM | modelo | MIT |
| XGBoost | modelo | Apache-2.0 |
| Optuna | optimización | MIT |
| SHAP, openpyxl | explicaciones, Excel | MIT |
| React, Vite, Tailwind CSS, TanStack Query, Recharts | interfaz | MIT |
| Lucide | iconos | ISC |
| Playwright (solo para generar entregables) | capturas | Apache-2.0 |
