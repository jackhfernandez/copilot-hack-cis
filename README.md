# Millennium Copilot

Demo para HACK[CIS] UNI 2026. Ayuda a un analista de cobranzas a priorizar contratos que podrían alcanzar **7 o más días de atraso en los 14 días posteriores al corte**, revisar la evidencia y decidir si corresponde una acción preventiva.

La demo usa **20 contratos sintéticos**, una regla ilustrativa de riesgo y métricas ficticias. La regla usa el historial de pagos; la cobertura GPS se muestra como contexto. Las cifras de rendimiento no se obtuvieron entrenando modelos ni demuestran una mejora por GPS. El Copilot estructura las evidencias del contrato y reutiliza la probabilidad del motor; las recomendaciones requieren revisión humana.

## Ejecución local

Requisitos: Python 3.11+, Node.js 22+ y npm.

### Backend en Linux (Zorin OS 18)

Desde la raíz del repositorio:

```bash
cp .env.example .env
mkdir -p data artifacts
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m uvicorn app.main:app --reload
```

Si la instalación de Python no incluye `ensurepip`, instala el paquete `python3-venv` de tu distribución o usa `uv venv .venv` y `uv pip install -e '.[dev]'`.

### Backend en Windows (PowerShell)

Desde la raíz del repositorio, con el lanzador `py` disponible:

```powershell
Copy-Item .env.example .env
New-Item -ItemType Directory -Force -Path data, artifacts | Out-Null
Set-Location backend
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Cada sistema operativo necesita su propio entorno `.venv`. Si ya tienes un `.env`, consérvalo y omite el comando que copia `.env.example`.

### Frontend en ambos sistemas

En otra terminal, desde la raíz:

```bash
cd frontend
npm ci
npm run dev
```

Si PowerShell bloquea el script `npm.ps1`, usa `npm.cmd ci` y `npm.cmd run dev`.

Abre [la aplicación](http://localhost:5173). FastAPI publica la documentación en [localhost:8000/docs](http://localhost:8000/docs). El proxy de Vite conecta `/api` con FastAPI en el mismo origen de la UI, en desarrollo y con `npm run preview`. Para servir `dist/` por otro medio, configura el fallback de las rutas React a `index.html` y el proxy de `/api` al backend.

## API interna

| Método y ruta | Respuesta |
| --- | --- |
| `GET /api/health` | Estado del proceso y proveedores configurados |
| `GET /api/contracts` | Bandeja ordenada y conteo de prioridad |
| `GET /api/contracts/{id}` | Puntaje, factores, pagos, cobertura GPS y acción sugerida |
| `GET /api/alerts` | Contratos del 20% de mayor riesgo |
| `GET /api/models/metrics` | Comparativo y serie temporal de demostración |
| `GET /api/predictions/export` | CSV sintético de la tabla `evaluacion` de la demo |
| `POST /api/copilot/chat` | Explicación estructurada para `{"id_contrato":"MLN-1056","question":"¿Existe suficiente información GPS?"}` |

Los proveedores `mock` funcionan sin credenciales. `MILLENNIUM_API_MODE=http` selecciona el adaptador HTTP, que responde con `503` en las rutas de contratos hasta implementar la especificación de Millennium. `AI_PROVIDER=mock` usa un agente local basado en reglas; cualquier otro valor devuelve `503` en el chat. Las claves solo se leen en el backend. La demo no realiza llamadas externas.

## Motor de datos

`backend/ml/` recibe tablas normalizadas. Estos nombres son **internos y provisionales**; se mapearán cuando se conozca el esquema oficial:

| Tabla | Columnas internas esperadas |
| --- | --- |
| `contratos` (snapshots) | `id_contrato`, `fecha_corte`, `fecha_vencimiento`, `producto`, `modelo_rastreador` |
| `pagos` | `id_pago`, `id_contrato`, `fecha_pago`, `fecha_vencimiento` |
| `viajes` | `id_viaje`, `id_contrato`, `fecha_inicio`, `fecha_fin`, `distance` |
| `puntos_gps` | `id_punto`, `id_contrato`, `fecha_gps`, `io16` |
| `estados_semanales` | `id_contrato`, `fecha_estado`, `dias_atraso` |
| `evaluacion` | `id_contrato`, `fecha_corte`; incluye todas las filas que se deben puntuar |

- `preprocessing.py`: reglas configurables, normalización de fechas en UTC y deduplicación. Usa estados semanales para detectar nuevos atrasos; excluye atrasos ya existentes al corte y deja sin etiqueta los negativos con seguimiento incompleto. La etiqueta provisional exige estado inicial en el corte y controles cada siete días.
- `features.py`: filtra eventos estrictamente antes del corte y del vencimiento correspondiente. Agrega pagos y, para el avanzado, cobertura y distancias GPS. Mantiene `distance` en km y convierte `io16` de m a km como señal separada. Sin observaciones, las distancias quedan faltantes; cero días con señal mide cobertura. No usa `ignition`, `totaldistance` ni coordenadas.
- `train.py` y `evaluate.py`: preparan una regresión logística solo con pagos y CatBoost con pagos, telemetría, producto y rastreador. `validate_and_train()` evalúa ambos sobre la misma población con etiqueta, con validación temporal expansiva. Reserva las últimas seis semanas calendario y purga cortes de entrenamiento cuyos horizontes alcanzan el inicio del siguiente período. Se prioriza `ceil(0,20 × N)` por corte, con desempate por contrato; el Recall@20% agregado es la suma de aciertos sobre la suma de positivos. Sin positivos, no se informa recall.
- `predict.py`: inferencia con artefactos locales Joblib, explicaciones de CatBoost con SHAP y exportación de `evaluacion` completa, en su orden original. `prob_atraso` es el nombre provisional configurable de la columna de probabilidad.

La comparación preparada mide el cambio entre las dos soluciones completas. Para atribuirlo específicamente al GPS habrá que contrastar el mismo estimador con y sin telemetría y revisar resultados por producto, modelo de rastreador y cobertura.

## Verificación

```bash
# Desde backend/, con el entorno Python activado
ruff check .
ruff format --check .
pytest -q
```

```bash
# Desde frontend/
npm run lint
npm run typecheck
npm run build
```

## Datos confidenciales y cierre del evento

- Guarda entradas locales en `data/`, modelos y exportaciones en `artifacts/` y credenciales en el `.env` del backend (archivo en la raíz). Git ignora estas rutas, los notebooks de trabajo y formatos habituales de datos y credenciales.
- Los notebooks locales deben conservarse sin salidas guardadas. Limpia todas las salidas y metadatos sensibles antes de guardar o compartir una copia. No pegues registros reales en conversaciones, issues, logs o servicios externos sin autorización.
- Al cierre, revisa qué copias se generaron y elimina los datos, modelos, CSV descargados, temporales, notebooks con salidas y copias de las credenciales según las indicaciones de Millennium. Revoca las claves temporales y confirma la eliminación en las ubicaciones autorizadas, incluidas copias y respaldos que correspondan.

## Pendientes

1. Documentación, autenticación y conexión autorizada a Millennium.
2. Mapeo de las seis tablas y confirmación de zona horaria, cadencia de estados, disponibilidad histórica de los campos, semántica de `io16` y formato oficial del CSV.
3. Entrenamiento y validación oficiales, prueba de aporte GPS y conexión de artefactos, evidencias y métricas reales a la API.
4. Integración opcional de un LLM autorizado y controles de acceso antes de usar información real.
