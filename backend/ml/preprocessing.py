"""Adaptadores de tablas normalizadas; los nombres oficiales se mapearán al recibirlas."""

from dataclasses import dataclass
from datetime import timedelta

import pandas as pd

SNAPSHOT_KEY = ["id_contrato", "fecha_corte"]


@dataclass(frozen=True)
class BusinessRules:
    delay_days: int = 7
    horizon_days: int = 14
    priority_fraction: float = 0.20
    official_weeks: int = 6
    lookback_days: int = 28

    def __post_init__(self) -> None:
        if min(self.delay_days, self.horizon_days, self.official_weeks, self.lookback_days) < 1:
            raise ValueError("Las ventanas y el umbral de atraso deben ser positivos.")
        if not 0 < self.priority_fraction <= 1:
            raise ValueError("La fracción priorizada debe estar en (0, 1].")


def normalize(frame: pd.DataFrame, dates: list[str], key: list[str]) -> pd.DataFrame:
    frame = frame.copy()
    for column in dates:
        frame[column] = pd.to_datetime(frame[column], utc=True, errors="raise")
    if frame[key + dates].isna().any().any():
        raise ValueError("La tabla contiene claves o fechas faltantes.")
    frame = frame.drop_duplicates()
    if frame.duplicated(key).any():
        raise ValueError(f"Duplicados en conflicto para {key}.")
    return frame


def build_target(
    snapshots: pd.DataFrame, weekly_states: pd.DataFrame, rules: BusinessRules
) -> pd.Series:
    """Etiqueta nuevos atrasos usando estados semanales, sin imputar negativos incompletos.

    Se exige estado inicial exacto al corte, y para negativos una observación por
    cada semana esperada dentro del horizonte. Una alerta observada basta para un positivo.
    """
    snapshots = normalize(snapshots[SNAPSHOT_KEY], ["fecha_corte"], SNAPSHOT_KEY)
    states = normalize(
        weekly_states[["id_contrato", "fecha_estado", "dias_atraso"]],
        ["fecha_estado"],
        ["id_contrato", "fecha_estado"],
    )
    histories = {
        contract: group.set_index("fecha_estado")["dias_atraso"].sort_index()
        for contract, group in states.groupby("id_contrato")
    }
    labels = []
    for row in snapshots.itertuples():
        history = histories.get(row.id_contrato)
        cutoff = row.fecha_corte
        initial = None if history is None else history.get(cutoff)
        if pd.isna(initial) or initial >= rules.delay_days:
            labels.append(pd.NA)
            continue
        end = cutoff + timedelta(days=rules.horizon_days)
        future = history[(history.index > cutoff) & (history.index <= end)]
        expected = pd.date_range(cutoff + timedelta(days=7), end, freq="7D")
        observed = future.reindex(expected)
        # El atraso se mide una vez por semana: estados intermedios no cambian la etiqueta.
        if observed.ge(rules.delay_days).any():
            labels.append(1)
        elif len(expected) and observed.notna().all():
            labels.append(0)
        else:
            labels.append(pd.NA)
    return pd.Series(labels, index=pd.MultiIndex.from_frame(snapshots), dtype="Int8", name="target")
