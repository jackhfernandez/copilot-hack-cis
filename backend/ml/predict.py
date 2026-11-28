from math import exp
from pathlib import Path

import pandas as pd

from ml.preprocessing import SNAPSHOT_KEY


def demo_probability(days_late: list[int]) -> float:
    """Regla ilustrativa determinista: no corresponde a un modelo entrenado."""
    logit = -2.2 + sum(days_late) * 0.23
    return round(1 / (1 + exp(-logit)), 4)


def predict_advanced(artifact: Path, features: pd.DataFrame) -> pd.Series:
    import joblib

    from ml.train import advanced_inputs

    # Cargar solo artefactos Joblib producidos localmente y de confianza.
    model = joblib.load(artifact)["advanced"]
    return pd.Series(model.predict_proba(advanced_inputs(features))[:, 1], index=features.index)


def explain_advanced(model, features: pd.DataFrame):
    import shap

    from ml.train import advanced_inputs

    return shap.TreeExplainer(model)(advanced_inputs(features))


def evaluation_csv(
    evaluation: pd.DataFrame, predictions: pd.Series, probability_column: str = "prob_atraso"
) -> str:
    """Una salida por cada fila de evaluación, en el orden de entrada."""
    if not probability_column or probability_column in SNAPSHOT_KEY:
        raise ValueError("Nombre de columna de probabilidad inválido.")
    rows = evaluation[SNAPSHOT_KEY].copy()
    keys = rows.assign(fecha_corte=pd.to_datetime(rows.fecha_corte, utc=True, errors="raise"))
    keys = pd.MultiIndex.from_frame(keys)
    if not predictions.index.is_unique:
        raise ValueError("Las predicciones deben ser únicas por contrato y corte.")
    aligned = predictions.reindex(keys)
    if not aligned.between(0, 1).all():
        raise ValueError("Cada fila de evaluación necesita una probabilidad válida.")
    rows[probability_column] = aligned.to_numpy()
    return rows.to_csv(index=False)
