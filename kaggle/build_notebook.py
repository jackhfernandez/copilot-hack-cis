# ruff: noqa: E501  (el notebook incluye texto y comandos largos)
"""Genera el notebook de Kaggle copiando el código de backend/ (única fuente de verdad).

python kaggle/build_notebook.py
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "kaggle" / "millennium_copilot_kaggle.ipynb"
SOURCE = "/kaggle/temp/millennium_src"
FILES = [
    "app/__init__.py",
    "app/schemas.py",
    "app/services/__init__.py",
    "app/services/workbook.py",
    "config/politica.json",
    "ml/__init__.py",
    "ml/preprocessing.py",
    "ml/policy.py",
    "ml/data.py",
    "ml/download.py",
    "ml/gps.py",
    "ml/batch.py",
    "ml/features.py",
    "ml/evaluate.py",
    "ml/models.py",
    "ml/validation.py",
    "ml/submission.py",
    "ml/scoring.py",
    "ml/train.py",
    "ml/predict.py",
    "ml/pipeline.py",
]

INTRO = """# Millennium Copilot · entrenamiento en Kaggle

Descarga el GPS por lotes, conserva solo **agregados diarios**, entrena, evalúa, explica y
exporta los resultados para la aplicación.

**Antes de ejecutar**
1. Notebook y dataset en **Private**. No compartir ni publicar: son datos confidenciales (Ley 29733).
2. *Settings → Internet: On*.
3. *Add-ons → Secrets*: crear `MILLENNIUM_API_KEY` y activarlo para este notebook.
4. *Add Input*: tu dataset privado con el Excel de cuotas y pagos (y, si existen,
   `estados_semanales.csv` y `evaluacion.csv`).
5. No ejecutes a la vez otra descarga: el límite de 240 peticiones/min es compartido.

El notebook no imprime registros individuales, códigos de unidad ni la clave. Al terminar el
evento, borra notebook, versiones, salidas y dataset."""

INSTALL = """import importlib.util
import subprocess
import sys

REQUIRED = {  # módulo: paquete; solo se instala lo que falte
    "catboost": "catboost>=1.2,<2",
    "shap": "shap>=0.47",
    "openpyxl": "openpyxl>=3.1",
    "httpx": "httpx>=0.27",
    "pydantic": "pydantic>=2.5",
    "sklearn": "scikit-learn>=1.4",
}
missing = [package for module, package in REQUIRED.items() if not importlib.util.find_spec(module)]
if missing:
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", *missing])
print("Instalado ahora:", missing or "nada; todo estaba disponible")"""

CONFIG = """# --- Configuración ---
PRUEBA_UNIDADES = 3  # primera vez: 3 (solo prueba la API). Luego: 0 = cartera completa
ETIQUETAS_DERIVADAS = False  # True: etiquetas provisionales si falta estados_semanales
PERMITIR_GPS_INCOMPLETO = False
CORTE = "2026-11-01"  # solo se usa información anterior a esta fecha
PETICIONES_POR_MINUTO = 120  # límite compartido: 240
CONTRATOS_POR_LOTE = 20
DIAS_POR_PETICION = 7
BASE_URL = "https://millenniumtracker.com/api/integrations/v1\""""

PREPARE = f"""from pathlib import Path

SOURCE = Path("{SOURCE}")
for folder in ("app/services", "config", "ml"):
    (SOURCE / folder).mkdir(parents=True, exist_ok=True)"""

IMPORTS = f"""import sys
import warnings
from datetime import date

sys.path.insert(0, "{SOURCE}")
for name in [m for m in sys.modules if m.split(".")[0] in ("app", "ml")]:
    del sys.modules[name]
warnings.filterwarnings("ignore")

from ml.data import find_official_table, load_installments, read_official_table
from ml.policy import load_policy

POLICY = load_policy()
CUTOFF = date.fromisoformat(CORTE)
START = date.fromisoformat(POLICY["entrenamiento"]["inicio_gps"])
INPUT = Path("/kaggle/input")
WORK = Path("/kaggle/working")
AGGREGATES = WORK / "agregados_gps"
OUTPUT = WORK / "salidas"
RAW = Path("/kaggle/temp/gps_lotes")"""

DATA = """workbooks = sorted(p for p in INPUT.rglob("*.xls*") if "cuotas" in p.name.lower())
if len(workbooks) != 1:
    raise RuntimeError(
        f"Se esperaba 1 Excel de cuotas y pagos en los inputs y hay {len(workbooks)}."
    )
installments, codes = load_installments(workbooks[0])
print(f"Excel leído: {len(codes)} contratos, {len(installments)} cuotas")

found = {
    p for p in INPUT.rglob("*")
    if p.stem in ("estados_semanales", "evaluacion") and p.suffix in (".csv", ".xlsx", ".parquet")
}
if len({p.parent for p in found}) > 1:
    raise RuntimeError("Coloca estados_semanales y evaluacion en la misma carpeta del dataset.")
OFFICIAL = next(iter(found)).parent if found else None
for table in ("estados_semanales", "evaluacion"):
    path = find_official_table(OFFICIAL, table)
    if path is not None:  # valida las columnas antes de descargar
        read_official_table(path, POLICY["tablas_oficiales"][table])
    print(f"{table:18s} {'DISPONIBLE' if path else 'FALTA'}")

if (
    not PRUEBA_UNIDADES
    and not ETIQUETAS_DERIVADAS
    and find_official_table(OFFICIAL, "estados_semanales") is None
):
    raise RuntimeError(
        "BLOQUEO: falta estados_semanales. Añádela al dataset o pon ETIQUETAS_DERIVADAS = True "
        "(todo quedará marcado como PROVISIONAL)."
    )"""

DOWNLOAD = """from pydantic import SecretStr

from ml.batch import download_aggregates, load_aggregates
from ml.download import Downloader, RateLimiter

try:
    from kaggle_secrets import UserSecretsClient

    API_KEY = SecretStr(UserSecretsClient().get_secret("MILLENNIUM_API_KEY").strip())
except Exception:
    raise RuntimeError(
        "No se pudo leer el secreto MILLENNIUM_API_KEY (Add-ons → Secrets, actívalo)."
    ) from None

selected = dict(sorted(codes.items())[:PRUEBA_UNIDADES]) if PRUEBA_UNIDADES else codes
downloader = Downloader(
    BASE_URL, API_KEY, RAW, RateLimiter(PETICIONES_POR_MINUTO)
)
report = await download_aggregates(
    downloader,
    selected,
    START,
    CUTOFF,
    AGGREGATES,
    POLICY["gps"],
    batch_size=CONTRATOS_POR_LOTE,
    days=DIAS_POR_PETICION,
    progress=lambda done, total: print(f"  {done}/{total} contratos", flush=True),
)
print(report)
activity, queried = load_aggregates(AGGREGATES, sorted(selected))
print(f"Vehículos con señal: {activity.id_contrato.nunique()} de {len(selected)}; "
      f"días-vehículo con señal: {len(activity)}")
if PRUEBA_UNIDADES:
    raise RuntimeError(
        "FIN DE LA PRUEBA (no es un fallo). Si no hubo ventanas fallidas ni recortadas, pon "
        "PRUEBA_UNIDADES = 0 y ejecuta todo de nuevo."
    )
if report["incomplete"] and not PERMITIR_GPS_INCOMPLETO:
    raise RuntimeError(
        f"{report['incomplete']} contratos quedaron incompletos {report['failure_reasons']}. "
        "Vuelve a ejecutar esta celda (reanuda); si persisten, revisa el motivo o pon "
        "PERMITIR_GPS_INCOMPLETO = True."
    )"""

TRAIN = """from ml.pipeline import run_pipeline

metrics = run_pipeline(
    installments,
    Path("/kaggle/temp/sin_cache"),
    OUTPUT,
    cutoff=CUTOFF,
    source="real",
    official=OFFICIAL,
    allow_derived=ETIQUETAS_DERIVADAS,
    telemetry=load_aggregates(AGGREGATES, sorted(codes)),
)"""

EVALUATE = """import matplotlib.pyplot as plt
import pandas as pd
from IPython.display import Markdown, display

OFICIAL = metrics["label_source"] == "oficial" and metrics["evaluation_source"] == "oficial"
STATUS = "oficial" if OFICIAL else "provisional"
display(Markdown(
    "## Validación interna con tablas oficiales\\nEl puntaje oficial lo calcula Millennium."
    if OFICIAL else
    f"## ⚠️ MÉTRICAS PROVISIONALES\\nEtiquetas: **{metrics['label_source']}** · "
    f"evaluación: **{metrics['evaluation_source']}**. No presentarlas como resultado oficial."
))
rows = [
    {
        "modelo": r["model"], "variables": r["feature_set"],
        "recall@20 desarrollo": r["development"]["recall_at_20"],
        "recall@20 prueba": r["test"]["recall_at_20"],
        "PR-AUC prueba": r["test"]["average_precision"],
        "Brier prueba": r["test"]["brier"],
    }
    for r in metrics["table"]
]
display(pd.DataFrame(rows).round(4))
gps = metrics["gps_comparison"]
base, plus = gps["pagos"]["test"], gps["pagos_gps"]["test"]
print("Modelo operativo:", metrics["selected"])
print(f"Mismo modelo ({gps['model']}), prueba: solo pagos {base['recall_at_20']} | "
      f"con GPS {plus['recall_at_20']} | atrasos reales: {base['positives']}")
print("Intervalo 95% de la mejora con GPS (cortes evaluados):", gps["interval"])
print("Regla sin ML, prueba:", metrics["heuristic"]["test"]["recall_at_20"])
print("Cortes desarrollo:", metrics["development_cutoffs"], "| prueba:", metrics["test_cutoffs"])
for finding in metrics["findings"]:
    print("-", finding["title"], ":", finding["detail"])

weekly = pd.DataFrame(metrics["weekly"]).set_index("cutoff")
ax = weekly[["baseline_recall", "advanced_recall"]].rename(
    columns={"baseline_recall": "solo pagos", "advanced_recall": "pagos + GPS"}
).plot.bar(figsize=(9, 3.5), color=["#eb6834", "#2a78d6"], ylim=(0, 1))
ax.set_title(f"Recall@20% por corte ({STATUS})")
plt.show()
display(pd.DataFrame(metrics["quality"])[["feature", "group", "missing", "issues"]])"""

EXPLAIN = """import joblib

from ml.features import build_features
from ml.policy import business_rules
from ml.predict import EXPLANATIONS, contributions

bundle = joblib.load(OUTPUT / "modelo.joblib")  # generado en esta misma sesión
known = installments.copy()
known.loc[known.completada >= pd.Timestamp(CUTOFF), "completada"] = pd.NaT
current = pd.DataFrame({"id_contrato": sorted(codes), "fecha_corte": CORTE})
features = build_features(
    current, known, *load_aggregates(AGGREGATES, sorted(codes)), business_rules()
)[bundle["columns"]]
effects = contributions(bundle["model"], features, features)
importance = effects.abs().mean().sort_values(ascending=False)
table = pd.DataFrame({
    "variable": importance.index,
    "descripcion": [EXPLANATIONS[name][1] for name in importance.index],
    "aporte_medio_absoluto": importance.to_numpy(),
})
table.to_csv(OUTPUT / "importancia_global.csv", index=False)
top = table.head(12).iloc[::-1]
plt.figure(figsize=(8, 4.5))
plt.barh(top.descripcion, top.aporte_medio_absoluto, color="#2a78d6")
plt.title(f"Importancia global en el corte ({STATUS}); asociación, no causalidad")
plt.tight_layout()
plt.show()
print("Motivos y acciones por contrato: salidas/alertas.csv (no se imprimen aquí).")"""

EXPORT = """import hashlib
import json
import zipfile
from importlib.metadata import version

manifest = {
    "estado": STATUS, "corte": CORTE, "etiquetas": metrics["label_source"],
    "evaluacion": metrics["evaluation_source"], "modelo": metrics["selected"],
    "versiones": {p: version(p) for p in ("scikit-learn", "catboost", "numpy", "pandas")},
}
(OUTPUT / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
ARCHIVE = WORK / f"millennium_resultados_{STATUS}.zip"
names = ["scoring.json", "metrics.json", "quality.json", "predicciones.csv", "alertas.csv",
         "modelo.joblib", "importancia_global.csv", "manifest.json"]
with zipfile.ZipFile(ARCHIVE, "w", zipfile.ZIP_DEFLATED) as archive:
    for name in names:
        archive.write(OUTPUT / name, name)
predictions = pd.read_csv(OUTPUT / "predicciones.csv")
assert predictions.iloc[:, -1].between(0, 1).all()
print(f"{ARCHIVE.name}: {ARCHIVE.stat().st_size / 1e6:.2f} MB, {len(predictions)} predicciones")
print("SHA-256:", hashlib.sha256(ARCHIVE.read_bytes()).hexdigest())"""

CLEAN = """import shutil

shutil.rmtree(RAW, ignore_errors=True)
shutil.rmtree(SOURCE, ignore_errors=True)
print("Temporales borrados. Descarga el .zip desde el panel Output.")"""

OUTRO = """## Integrar en la aplicación (en tu equipo)

```powershell
Expand-Archive "$HOME\\Downloads\\millennium_resultados_provisional.zip" "$HOME\\millennium-privado\\salidas" -Force
```
```powershell
.\\run.ps1 -Modo real
```

Usa el nombre `..._oficial.zip` cuando corresponda. La app lee `scoring.json` y `metrics.json`;
requiere el mismo corte. Carga `modelo.joblib` solo si lo generaste tú."""


def cell(kind: str, text: str) -> dict:
    result = {"cell_type": kind, "metadata": {}, "source": text.splitlines(keepends=True)}
    if kind == "code":
        result |= {"execution_count": None, "outputs": []}
    return result


def build() -> str:
    cells = [
        cell("markdown", INTRO),
        cell("markdown", "## 1. Dependencias y configuración"),
        cell("code", INSTALL),
        cell("code", CONFIG),
        cell("markdown", "## 2. Código del proyecto (copiado de `backend/`; no editar aquí)"),
        cell("code", PREPARE),
    ]
    for name in FILES:
        content = (ROOT / "backend" / name).read_text(encoding="utf-8")
        cells.append(cell("code", f"%%writefile {SOURCE}/{name}\n{content}"))
    for title, code in (
        ("## 3. Datos y tablas oficiales", [IMPORTS, DATA]),
        ("## 4. GPS por lotes (solo agregados)", [DOWNLOAD]),
        ("## 5. Entrenamiento con validación temporal", [TRAIN]),
        ("## 6. Evaluación", [EVALUATE]),
        ("## 7. Explicabilidad", [EXPLAIN]),
        ("## 8. Exportación", [EXPORT, CLEAN]),
    ):
        cells.append(cell("markdown", title))
        cells.extend(cell("code", item) for item in code)
    cells.append(cell("markdown", OUTRO))
    notebook = {
        "cells": cells,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python"},
        },
        "nbformat": 4,
        "nbformat_minor": 4,
    }
    return json.dumps(notebook, ensure_ascii=False, indent=1) + "\n"


if __name__ == "__main__":
    OUTPUT.write_text(build(), encoding="utf-8", newline="\n")
    print(f"Notebook generado: {OUTPUT}")
