# Millennium Copilot

Proyecto para HACK[CIS] UNI 2026. La meta del modelo es predecir qué contratos alcanzarán **7 o más días de atraso en los 14 días posteriores al corte**. La integración actual permite revisar cuotas reales del reto y consultar cobertura histórica de Millennium Tracker.

En modo real, la bandeja ordena por antigüedad y cantidad de cuotas vencidas sin completar. Prioriza hasta el 20% de todos los contratos (redondeado hacia arriba), seleccionados solo entre quienes tienen cuotas vencidas. Aún no hay probabilidades ni métricas validadas. Sin credenciales, el modo `mock` conserva el recorrido de demostración con datos sintéticos identificados.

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
python -m uvicorn app.main:app --reload --no-access-log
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
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --no-access-log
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

### Conectar los datos reales del reto

Coloca el Excel autorizado en una ubicación local, por ejemplo `../millenium-data/` respecto al repositorio. En el `.env` de la raíz, configura y reinicia el backend:

```env
MILLENNIUM_API_MODE=http
MILLENNIUM_API_BASE_URL=https://millenniumtracker.com/api/integrations/v1
MILLENNIUM_API_KEY=
MILLENNIUM_WORKBOOK_PATH=../millenium-data/millennium-cuotas-y-pagos-1nov.xlsx
MILLENNIUM_CUTOFF_DATE=2026-11-01
AI_PROVIDER=mock
```

Completa `MILLENNIUM_API_KEY` con tu clave autorizada. Puedes usar rutas absolutas o relativas a la raíz del repositorio; el lector admite XLSX binario y la copia del reto codificada en Base64. Usa el corte correspondiente al archivo. Para el corte del 1 de noviembre se excluyen los pagos de ese día y posteriores, así como las cuotas refinanciadas del conteo de atrasos.

La bandeja se carga desde el Excel. **Consultar cobertura GPS**, en el detalle, llama desde FastAPI a `GET /code/{code}` con el encabezado `X-API-Key`. También se consulta al preguntar por GPS en Copilot. Cada consulta pide las 24 horas anteriores al corte (hora de Lima) y muestra solo cobertura agregada. La clave, los códigos de unidad y las posiciones no se exponen al frontend. Si el servicio no responde o restringe el intervalo, el historial de pagos sigue disponible y el GPS indica la limitación.

Mantén ambos servidores en localhost al usar datos reales: todavía no hay controles de acceso para publicar esta aplicación. `AI_PROVIDER=mock` ejecuta el asistente basado en reglas localmente; ninguna evidencia se envía a un LLM.

## API interna

| Método y ruta | Respuesta |
| --- | --- |
| `GET /api/health` | Estado del proceso y proveedores configurados |
| `GET /api/contracts` | Bandeja ordenada y conteo de prioridad |
| `GET /api/contracts/{id}` | Pagos, evidencias y acción sugerida; agrega `?gps=true` para consultar Tracker en modo real |
| `GET /api/alerts` | Contratos priorizados según el modo configurado |
| `GET /api/models/metrics` | Resultados ilustrativos en `mock`; estado pendiente en modo real |
| `GET /api/predictions/export` | CSV sintético en `mock`; `409` en modo real hasta contar con predicciones oficiales |
| `POST /api/copilot/chat` | Explicación estructurada para `{"id_contrato":"MLN-1056","question":"¿Existe suficiente información GPS?"}` |

El modo `mock` no realiza llamadas externas. Si falta el Excel en modo real, la API de contratos responde con `503`. Las recomendaciones de Copilot requieren revisión humana.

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

1. Obtener los estados semanales y la tabla `evaluacion`; confirmar el formato oficial del CSV y el esquema de las señales GPS para entrenamiento.
2. Entrenar y validar ambos modelos, medir el aporte de GPS y conectar los artefactos y las métricas oficiales a la API.
3. Incorporar controles de acceso antes de habilitar el modo real fuera de localhost y, si se autoriza, integrar un LLM.
