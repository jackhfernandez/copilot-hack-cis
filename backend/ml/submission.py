"""CSV de entrega según la plantilla de Millennium: mismas columnas, filas y orden."""

from io import StringIO
from pathlib import Path

import numpy as np
import pandas as pd

TEMPLATE_NAME = "plantilla_predicciones.csv"


def read_template(path: Path, mapping: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Devuelve la plantilla tal cual (texto) y sus claves normalizadas."""
    raw = pd.read_csv(path, dtype=str, encoding="utf-8-sig", keep_default_na=False)
    expected = [mapping["id_contrato"], mapping["fecha_corte"], mapping["probabilidad"]]
    if list(raw.columns) != expected:
        raise ValueError(
            f"La plantilla debe tener las columnas {expected}; ajusta tablas_oficiales."
        )
    keys = pd.DataFrame(
        {
            "id_contrato": raw[mapping["id_contrato"]].str.strip(),
            "fecha_corte": raw[mapping["fecha_corte"]].str.strip(),
        }
    )
    if keys.duplicated().any() or keys.eq("").any().any():
        raise ValueError("La plantilla tiene claves vacías o duplicadas.")
    return raw, keys


def submission_text(raw: pd.DataFrame, probabilities: np.ndarray, column: str) -> str:
    values = np.asarray(probabilities, dtype=float)
    if len(values) != len(raw) or not np.isfinite(values).all():
        raise ValueError("Cada fila de la plantilla necesita una probabilidad.")
    if (values < 0).any() or (values > 1).any():
        raise ValueError("Hay probabilidades fuera de [0, 1].")
    filled = raw.copy()
    filled[column] = [f"{value:.6f}" for value in values]
    return filled.to_csv(index=False, lineterminator="\n")


def write_submission(template: Path, output: Path, text: str) -> None:
    """Conserva la marca BOM y el salto de línea de la plantilla."""
    original = template.read_bytes()
    encoding = "utf-8-sig" if original.startswith(b"\xef\xbb\xbf") else "utf-8"
    newline = "\r\n" if b"\r\n" in original else "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding=encoding, newline=newline)


def check_submission(template: Path, submission: Path, mapping: dict) -> list[str]:
    """Problemas del CSV de entrega (lista vacía si es válido). No muestra registros."""
    problems = []
    raw, _ = read_template(template, mapping)
    text = submission.read_text(encoding="utf-8-sig")
    result = pd.read_csv(StringIO(text), dtype=str, keep_default_na=False)
    if list(result.columns) != list(raw.columns):
        return ["Columnas u orden de columnas distintos a la plantilla."]
    if len(result) != len(raw):
        return [f"La plantilla tiene {len(raw)} filas y la entrega {len(result)}."]
    for key in (mapping["id_contrato"], mapping["fecha_corte"]):
        if not result[key].equals(raw[key]):
            problems.append(f"La columna {key} no coincide fila por fila.")
    values = pd.to_numeric(result[mapping["probabilidad"]], errors="coerce")
    if values.isna().any():
        problems.append("Hay probabilidades vacías o no numéricas.")
    elif not values.between(0, 1).all():
        problems.append("Hay probabilidades fuera de [0, 1].")
    if result[mapping["id_contrato"]].duplicated().any():
        problems.append("Hay clientes duplicados.")
    return problems
