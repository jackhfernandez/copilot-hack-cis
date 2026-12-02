# Millennium Copilot

**Cobranza preventiva para leasing de vehículos** · HACK[CIS] UNI 2026, track IA & Fintech (Millennium) · licencia MIT

Anticipa qué contratos pasarán a tener **7 o más días de atraso en las próximas dos semanas**, explica por qué y propone una gestión que **una persona aprueba, ajusta o descarta**.

| Necesidad de cobranzas | Cómo la resuelve |
| --- | --- |
| ¿A quién reviso hoy? | Bandeja con el 20% de mayor riesgo entre los contratos aún prevenibles; la mora vigente va aparte |
| ¿Por qué? | Factores del modelo en lenguaje de negocio, evidencia de pagos y GPS, incertidumbre y calidad de datos |
| ¿Qué hago? | Acción, canal, plazo y guion desde una política configurable; nunca sanciones ni bloqueos |
| ¿Se puede confiar? | Validación temporal sin fuga, comparación contra una regla simple y contra solo pagos, intervalos |
| ¿Cuánto vale? | Simulador con capacidad, costos y efectividad editables, y efectividad mínima para recuperar el costo |
| ¿Y los datos nuevos? | **Nuevas predicciones**: un contrato o un archivo, validación, vista previa, confirmación y exportación, sin reentrenar |
| ¿Cómo reparto mi equipo? | **Plan de cobranza** por capacidad y perfil, mora y revisión técnica aparte, informe ejecutivo |

- **Agente**: 18 herramientas de solo lectura, traza y evidencia visibles; rechaza sanciones y datos personales. Por reglas, u opcionalmente con un modelo local (Ollama) cuyas cifras se verifican. Ver [docs/AGENTE.md](docs/AGENTE.md).
- **Modelos**: regresión logística, Random Forest, Extra Trees, HistGradientBoosting, CatBoost, LightGBM, XGBoost, Optuna y ensamble, con SHAP. Todo en CPU.
- **Documentación**: [arquitectura](docs/ARQUITECTURA.md) · [metodología](docs/METODOLOGIA.md) · [agente](docs/AGENTE.md) · [nuevas predicciones](docs/NUEVAS_PREDICCIONES.md) · [eliminación de datos](docs/ELIMINACION_DE_DATOS.md) · [checklist de entrega](entregables/CHECKLIST.md) · [progreso](PROGRESO.md)

> La demostración pública usa datos **100% sintéticos**, generados con una relación artificial entre uso y atraso. Sus métricas ejercitan el sistema; no dicen nada sobre la cartera real. Las cifras reales no se versionan.

> **Resultados provisionales**: toda métrica sobre la cartera real usa etiquetas reconstruidas desde la planilla, porque faltan los `estados_semanales` oficiales, y no hay una prueba final independiente.

Guion de la demostración: [DEMO.md](DEMO.md).

## Entregables oficiales del reto

La carpeta [`predicciones/`](predicciones/) contiene **exactamente** los dos CSV exigidos (únicos datos reales permitidos en el repositorio):

| Archivo | Filas | Regla |
| --- | --- | --- |
| `predicciones_contrato.csv` | 492 | Contrato: 7+ días de atraso en 14 días. Solo información hasta el 1 de noviembre. |
| `predicciones_cuota.csv` | 702 (351 clientes × 2 cuotas) | Cuota: pagada con 7+ días de atraso o impaga. GPS estrictamente anterior al vencimiento, hasta el 8 de nov. |

Las etiquetas de entrenamiento se reconstruyen desde el Excel; la validación es **provisional**, no la evaluación oficial. Metodología por cuota y sus pruebas anti-fuga: [`docs/CUOTAS.md`](docs/CUOTAS.md). Reproducir (requiere los datos privados autorizados, fuera del repositorio):

```powershell
.\entrenar.ps1            # contrato
.\datos.ps1 semana2       # GPS 1-8 nov (opcional, reanudable)
.\datos.ps1 cuotas        # cuota
.\datos.ps1 entregar      # valida ambos y copia a predicciones```

## Ejecutar en Windows

Requisitos: Python 3.11+ y Node.js 22+. Desde la raíz, en PowerShell:

```powershell
.\run.ps1
```

Abre <http://localhost:5173>. La primera vez instala dependencias y entrena la demo sintética.

Si la ejecución de scripts está deshabilitada, permite scripts locales solo en esa ventana:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
```

| Script | Para qué |
| --- | --- |
| `.\run.ps1` | Demo sintética (`-Regenerar` la vuelve a crear; `-IA auto` usa Ollama) |
| `.\run.ps1 -Modo real` | Aplicación con los resultados reales, solo en localhost |
| `.\run.ps1 -IA auto` | Agente con modelo local si Ollama está activo (`ollama pull qwen3:1.7b`) |
| `.\preparar.ps1` | Instala dependencias y recupera los agregados GPS del respaldo |
| `.\entrenar.ps1` | Reproduce todo: recuperar, optimizar, entrenar, generar y validar el CSV |
| `.\pruebas.ps1` | Ruff, Pytest, lint, tipos, build y revisión de privacidad |
| `.\datos.ps1 <comando>` | Comandos sueltos: `inspeccionar`, `recuperar`, `optimizar`, `entrenar`, `validar-csv` |

## Datos reales (solo en tu equipo)

La carpeta privada se define con la variable `MILLENNIUM_DATA_DIR`. Si no existe, se busca `millennium-privado` junto al repositorio o en una carpeta superior.

```text
millennium-cuotas-y-pagos-1nov.xlsx
plantilla_predicciones.csv
respaldo_gps.zip                      agregados diarios por vehículo (sin puntos ni ubicaciones)
estados_semanales.csv                 (cuando se entregue)
evaluacion.csv                        (cuando se entregue)
```

```powershell
$env:MILLENNIUM_DATA_DIR = "C:\ruta\a\millennium-privado"
```

```powershell
.\entrenar.ps1
```

```powershell
.\run.ps1 -Modo real
```

`entrenar.ps1` usa etiquetas derivadas mientras no exista la tabla oficial; después, `.\entrenar.ps1 -Etiquetas oficiales`. No descarga GPS. La descarga por API (`.\datos.ps1 descargar`) y el notebook de [`kaggle/`](kaggle/) quedan como alternativa y no son necesarios.

| Salida en `salidas\` | Contenido |
| --- | --- |
| `entrega\predicciones_millennium.csv` | **Entrega oficial**: columnas, filas y orden de la plantilla |
| `reportes\ranking_top20.csv` | Ranking interno del 20% de mayor riesgo |
| `reportes\variante_mora.csv` | Variante del tratamiento de contratos ya en mora |
| `alertas.csv` | Motivo y acción por contrato en alerta o en mora |
| `metrics.json`, `quality.json`, `scoring.json`, `optimizacion.json`, `modelo.joblib` | Evidencia y modelo |

## Generar entregables

Con la demo en marcha (`.\run.ps1`) y las dependencias de `pip install -e ".\backend[entregables]"` (usa Microsoft Edge y `ffmpeg`):

```powershell
backend\.venv\Scripts\python.exe entregables\video.py --salida "$env:MILLENNIUM_DATA_DIR\entregables"
```

```powershell
backend\.venv\Scripts\python.exe entregables\laminas.py --metricas "$env:MILLENNIUM_DATA_DIR\salidas\metrics.json" --capturas "$env:MILLENNIUM_DATA_DIR\entregables\capturas" --salida "$env:MILLENNIUM_DATA_DIR\entregables\millennium_copilot.pdf"
```

Con la demo en marcha, `entregables\e2e.py` recorre la aplicación en el navegador (escritorio y móvil).

El video solo se graba en modo demo. Las láminas usan cifras agregadas y se guardan fuera del repositorio.

## Reglas de negocio

Todo se ajusta en [`backend/config/politica.json`](backend/config/politica.json): umbral de atraso, horizonte, fracción priorizada, ventanas, definiciones GPS, semanas de prueba, columnas de las tablas oficiales, nombre de la columna de probabilidad y textos de cada gestión. Tras cambiarlo, reinicia y vuelve a entrenar. Si cambia el horizonte a un valor que no sea múltiplo de 7, revisa `build_target`.

## Método y resguardos

Resumen; detalle en [docs/METODOLOGIA.md](docs/METODOLOGIA.md).

- **Corte temporal**: variables solo con hechos anteriores al corte (con pruebas automáticas); el ajuste solo usa horizontes ya concluidos.
- **GPS faltante**: un día sin reportes no es 0 km; la cobertura es una variable aparte.
- **Selección**: en cortes de desarrollo; los de prueba ya se examinaron y no son una evaluación independiente.
- **Privacidad**: sin coordenadas ni códigos de unidad en los agregados; la API solo acepta `localhost`.

### Limitaciones conocidas

- Etiquetas derivadas: no equivalen a `estados_semanales`.
- Pocas semanas con GPS (31 ago – 1 nov): alta varianza; el aporte del GPS puede no ser concluyente.
- La planilla muestra la fecha de vencimiento vigente: una reprogramación posterior a un corte no se detecta.
- Cómo puntuar contratos ya en mora debe confirmarlo Millennium (`entrega.mora_vigente`).
- Sin autenticación: no publiques la aplicación en una red con datos reales.

## Verificación

```powershell
.\pruebas.ps1
```

## Estructura

| Carpeta | Contenido |
| --- | --- |
| `backend/ml` | descarga, limpieza, variables, modelos, explicaciones, política, CLI, datos sintéticos |
| `backend/app` | API FastAPI, cartera y agente (`app/agent`) |
| `frontend/src` | interfaz React |

Contrato de la API: `backend/app/schemas.py` ↔ `frontend/src/types/api.ts`; documentación en <http://localhost:8000/docs>.

## Cierre del evento

Sigue [docs/ELIMINACION_DE_DATOS.md](docs/ELIMINACION_DE_DATOS.md). Git ignora datos, salidas, `.env`, Excel, CSV y modelos.

## Licencia

[MIT](LICENSE).
