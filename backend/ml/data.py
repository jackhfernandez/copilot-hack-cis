"""Limpieza e integración de cuotas/pagos y de las tablas oficiales cuando existan."""

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from app.services.workbook import read_installments

INSTALLMENT_COLUMNS = ["id_contrato", "cuota", "vencimiento", "completada", "refinanciada"]


def load_installments(path: Path) -> tuple[pd.DataFrame, dict[str, str]]:
    """Devuelve las cuotas normalizadas y el mapa contrato -> código de unidad (solo en memoria)."""
    contracts = read_installments(path)
    rows, codes = [], {}
    for contract, installments in contracts.items():
        for number, item in installments.items():
            rows.append(
                (
                    contract,
                    number,
                    item.due_date,
                    item.completed,
                    item.refinanced,
                    item.first_payment,
                )
            )
            codes[contract] = item.code
    frame = pd.DataFrame(rows, columns=[*INSTALLMENT_COLUMNS, "primer_pago"])
    return clean_installments(frame), codes


def clean_installments(frame: pd.DataFrame) -> pd.DataFrame:
    if "primer_pago" not in frame.columns:
        frame = frame.assign(primer_pago=pd.NaT)
    frame = frame[[*INSTALLMENT_COLUMNS, "primer_pago"]].copy()
    frame["id_contrato"] = frame["id_contrato"].astype(str).str.strip()
    for column in ("vencimiento", "completada", "primer_pago"):
        frame[column] = pd.to_datetime(frame[column]).dt.normalize()
    frame = frame.drop_duplicates()
    if frame["vencimiento"].isna().any():
        raise ValueError("Hay cuotas sin fecha de vencimiento.")
    if frame.duplicated(["id_contrato", "cuota"]).any():
        raise ValueError("Hay cuotas duplicadas con datos distintos.")
    return frame.sort_values(["id_contrato", "vencimiento", "cuota"], ignore_index=True)


def days_overdue(installments: pd.DataFrame, day: pd.Timestamp) -> int:
    """Antigüedad, a una fecha, de la cuota vencida más antigua que seguía impaga."""
    open_rows = installments[
        ~installments.refinanciada
        & (installments.vencimiento < day)
        & ~(installments.completada < day)
    ]
    return 0 if open_rows.empty else int((day - open_rows.vencimiento.min()).days)


def derive_weekly_states(installments: pd.DataFrame, days: list[date]) -> pd.DataFrame:
    """Estados reconstruidos desde la planilla. NO son los estados_semanales oficiales."""
    rows = []
    for contract, group in installments.groupby("id_contrato"):
        due = group.vencimiento.to_numpy()
        done = group.completada.to_numpy()
        valid = ~group.refinanciada.to_numpy(dtype=bool)
        first = group.vencimiento.min()
        for day in map(pd.Timestamp, days):
            if day < first:
                continue
            moment = np.datetime64(day)
            unpaid = valid & (due < moment) & ~(done < moment)
            overdue = (
                int((moment - due[unpaid].min()) / np.timedelta64(1, "D")) if unpaid.any() else 0
            )
            rows.append((contract, day, overdue))
    return pd.DataFrame(rows, columns=["id_contrato", "fecha_estado", "dias_atraso"])


def weekly_cutoffs(start: date, end: date, step: int = 7) -> list[date]:
    """Cortes alineados hacia atrás desde `end` (incluido)."""
    days = []
    current = end
    while current >= start:
        days.append(current)
        current -= timedelta(days=step)
    return days[::-1]


def find_official_table(directory: Path | None, name: str) -> Path | None:
    if directory is None:
        return None
    for suffix in (".csv", ".xlsx", ".parquet"):
        path = directory / f"{name}{suffix}"
        if path.is_file():
            return path
    return None


def read_official_table(path: Path, mapping: dict[str, str]) -> pd.DataFrame:
    readers = {".csv": pd.read_csv, ".xlsx": pd.read_excel, ".parquet": pd.read_parquet}
    frame = readers[path.suffix](path)
    missing = [source for source in mapping.values() if source not in frame.columns]
    if missing:
        raise ValueError(
            f"{path.name}: faltan columnas {missing}. Ajusta tablas_oficiales en politica.json."
        )
    frame = frame[list(mapping.values())]
    frame.columns = list(mapping)
    frame["id_contrato"] = frame["id_contrato"].astype(str).str.strip()
    return frame
