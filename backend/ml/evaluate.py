from datetime import timedelta
from math import ceil

import pandas as pd

from ml.preprocessing import SNAPSHOT_KEY, BusinessRules


def priority_size(total: int, fraction: float) -> int:
    return ceil(total * fraction)


def recall_at_priority(scored: pd.DataFrame, rules: BusinessRules) -> float | None:
    """Prioriza por corte; agrega aciertos y positivos entre cortes."""
    positives = scored["target"].sum()
    if not positives:
        return None
    ordered = scored.sort_values(["probability", "id_contrato"], ascending=[False, True])
    hits = sum(
        group.head(priority_size(len(group), rules.priority_fraction))["target"].sum()
        for _, group in ordered.groupby("fecha_corte")
    )
    return float(hits / positives)


def official_holdout(
    index: pd.MultiIndex, rules: BusinessRules
) -> tuple[pd.MultiIndex, pd.MultiIndex]:
    """Reserva las últimas semanas calendario y purga etiquetas solapadas."""
    cutoffs = index.get_level_values(SNAPSHOT_KEY[1])
    if cutoffs.empty:
        return index, index
    last_cutoff = cutoffs.max().normalize()
    last_week = last_cutoff - timedelta(days=last_cutoff.weekday())
    first_week = last_week - timedelta(weeks=rules.official_weeks - 1)
    return (
        index[cutoffs + timedelta(days=rules.horizon_days) < first_week],
        index[cutoffs >= first_week],
    )


def temporal_splits(
    development_index: pd.MultiIndex, rules: BusinessRules
) -> list[tuple[pd.MultiIndex, pd.MultiIndex]]:
    """Validación expansiva por corte, siempre posterior a las etiquetas de ajuste."""
    cutoffs = development_index.get_level_values(SNAPSHOT_KEY[1])
    splits = []
    for cutoff in cutoffs.unique().sort_values():
        # El estado de un día solo usa hechos anteriores a ese día: una etiqueta cuyo horizonte
        # termina en el corte evaluado ya era observable, igual que en la inferencia final.
        training = cutoffs + timedelta(days=rules.horizon_days) <= cutoff
        if training.any():
            splits.append((development_index[training], development_index[cutoffs == cutoff]))
    return splits
