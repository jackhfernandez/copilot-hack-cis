# Millennium Copilot

Cobranza preventiva para leasing de vehículos (HACK[CIS] UNI 2026, track Fintech). Estima qué contratos llegarán a **7 o más días de atraso en los 14 días posteriores al corte**, explica por qué y propone una gestión que **una persona debe revisar**.

- **Modelo**: compara regresión logística, Random Forest, HistGradientBoosting y CatBoost con validación temporal purgada, priorizando Recall@20%; el mismo estimador se evalúa con y sin GPS.
- **Agente**: planifica y encadena 11 herramientas de solo lectura, muestra la traza y la evidencia, rechaza sanciones. Funciona con reglas locales o con un LLM local (Ollama).
- **Producto**: resumen, bandeja (prevención / mora), ficha del contrato con revisión humana, rendimiento, impacto económico y CSV.

> La demostración usa datos **100% sintéticos**, generados con una relación artificial entre uso y atraso. Sus métricas ejercitan el sistema; no dicen nada sobre la cartera real.

## Ejecutar en Windows

Requisitos: Python 3.11+ y Node.js 22+. Desde la raíz, en PowerShell:

```powershell
.\run.ps1
```

Abre <http://localhost:5173>. La primera vez instala dependencias y entrena la demo (unos minutos).

Si Windows indica que la ejecución de scripts está deshabilitada, puedes permitir scripts locales solo en esa ventana (no cambia la configuración del equipo) y volver a ejecutar:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
```

Con LLM local (`ollama serve` activo y el modelo `qwen2.5:3b` descargado):

```powershell
.\run.ps1 -IA auto
```

En Linux/macOS: `cd backend && python -m venv .venv && .venv/bin/pip install -e '.[dev]' && .venv/bin/python -m ml.cli demo && .venv/bin/python -m uvicorn app.main:app` y, en otra terminal, `cd frontend && npm ci && npm run dev`.

## Datos reales (solo en tu equipo)

En `%USERPROFILE%\millennium-privado` (otra ruta: variable `MILLENNIUM_PRIVATE_DIR`):

```text
millennium-cuotas-y-pagos-1nov.xlsx
.env                      MILLENNIUM_API_KEY=...
                          MILLENNIUM_API_BASE_URL=https://millenniumtracker.com/api/integrations/v1
estados_semanales.csv     (cuando se entregue)
evaluacion.csv            (cuando se entregue)
```

```powershell
.\datos.ps1 inspeccionar
```

```powershell
.\datos.ps1 descargar --limite-contratos 3
```

```powershell
.\datos.ps1 descargar
```

```powershell
.\datos.ps1 entrenar --etiquetas derivadas
```

```powershell
.\run.ps1 -Modo real
```

| Paso | Detalle |
| --- | --- |
| `inspeccionar` | Muestra hojas, columnas y qué tablas oficiales faltan. No imprime registros. |
| `descargar` | Incremental y reanudable; 120 peticiones/min por defecto (`--por-minuto`, límite compartido 240); respeta `Retry-After`. Unas 4 500 peticiones para 498 unidades (aprox. 40 min). Que **una sola persona del equipo** descargue a la vez. |
| `entrenar` | Sin `estados_semanales` se detiene. `--etiquetas derivadas` reconstruye etiquetas desde la planilla y marca todo como provisional. Salidas en `millennium-privado\salidas`. |

Salidas: `predicciones.csv` (`id_contrato, fecha_corte, prob_atraso`, todas las filas de `evaluacion` en su orden), `alertas.csv` (motivo y acción), `metrics.json`, `quality.json`, `scoring.json`, `modelo.joblib`.

## Entrenar en Kaggle (autorizado por Millennium)

[`kaggle/millennium_copilot_kaggle.ipynb`](kaggle/millennium_copilot_kaggle.ipynb) descarga el GPS por lotes guardando solo agregados diarios, entrena y exporta un `.zip`.

1. Dataset **privado** con el Excel (y `estados_semanales.csv`, `evaluacion.csv` si existen).
2. Importa el notebook, mantenlo privado, activa *Internet*, añade el dataset y el secreto `MILLENNIUM_API_KEY`.
3. *Run All* con `PRUEBA_UNIDADES = 3`; luego `0` (y `ETIQUETAS_DERIVADAS = True` si faltan los estados).
4. Extrae el `.zip` en `millennium-privado\salidas` y ejecuta `.un.ps1 -Modo real`.

Si cambias código en `backend/` o `politica.json`, regenera con `python kaggle/build_notebook.py`. No subas el notebook con salidas.

## Reglas de negocio

Todo se ajusta en [`backend/config/politica.json`](backend/config/politica.json): umbral de atraso, horizonte, fracción priorizada, ventanas, definiciones GPS, semanas de prueba, columnas de las tablas oficiales, nombre de la columna de probabilidad y textos de cada gestión. Tras cambiarlo, reinicia y vuelve a entrenar. Si cambia el horizonte a un valor que no sea múltiplo de 7, revisa `build_target`.

## Método y resguardos

- **Corte temporal**: variables solo con eventos estrictamente anteriores al corte (hay prueba automática). Los entrenamientos de validación usan etiquetas cuyo horizonte terminó antes del corte evaluado; con `evaluacion` oficial se purga todo lo que alcance su primer corte.
- **GPS faltante**: un día sin reportes no genera actividad (no es 0 km); la cobertura distingue "sin señal" de "no consultado".
- **Unidades**: odómetro leído con su unidad (km o m); distancia por odómetro diario y, si no es utilizable, velocidad × intervalos de hasta 5 min. No se usa `ignition`.
- **Privacidad**: la caché descarta coordenadas, direcciones y códigos de unidad; la API solo acepta `localhost`; el `.env` privado se lee solo en modo real.
- **Selección**: se elige con cortes de desarrollo; los de prueba se informan aparte, junto a una regla sin ML y un intervalo bootstrap de la mejora con GPS.

### Limitaciones conocidas

- La marca "Refinanciada" del Excel refleja el estado al 1 de noviembre; excluir esas cuotas en cortes anteriores puede introducir sesgo.
- Con el GPS del 31 ago al 1 nov quedan pocos cortes etiquetados: las métricas tienen alta varianza.
- Las etiquetas derivadas no equivalen a `estados_semanales`.
- No hay autenticación: no publiques la aplicación en una red.

## Verificación

```powershell
cd backend; .venv\Scripts\python.exe -m ruff check .; .venv\Scripts\python.exe -m pytest -q
```

```powershell
cd frontend; npm.cmd run lint; npm.cmd run typecheck; npm.cmd run build
```

## Estructura

| Carpeta | Contenido |
| --- | --- |
| `backend/ml` | descarga, limpieza, variables, modelos, explicaciones, política, CLI, datos sintéticos |
| `backend/app` | API FastAPI, cartera y agente (`app/agent`) |
| `frontend/src` | interfaz React |

Contrato de la API: `backend/app/schemas.py` ↔ `frontend/src/types/api.ts`; documentación en <http://localhost:8000/docs>.

## Cierre del evento

Elimina `millennium-privado` (datos, caché GPS, salidas, claves) y cualquier copia según las indicaciones de Millennium. Git ignora `data/`, `artifacts/`, `.env`, Excel, CSV y modelos.
