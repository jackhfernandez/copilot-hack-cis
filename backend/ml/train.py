"""Modelos de referencia para experimentación local con tablas ya normalizadas."""

from pathlib import Path

import joblib
import pandas as pd
from catboost import CatBoostClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from ml.evaluate import official_holdout, recall_at_priority, temporal_splits
from ml.features import GPS_FEATURES, PAYMENT_FEATURES, TRACKER_FEATURES
from ml.preprocessing import BusinessRules


def advanced_inputs(features: pd.DataFrame) -> pd.DataFrame:
    features = features[PAYMENT_FEATURES + GPS_FEATURES + TRACKER_FEATURES].copy()
    for column in TRACKER_FEATURES:
        features[column] = features[column].astype("string").fillna("desconocido").astype(str)
    return features


def fit_pair(features: pd.DataFrame, target: pd.Series) -> dict:
    target = target.reindex(features.index).dropna().astype(int)
    if target.nunique() != 2:
        raise ValueError("Se requieren positivos y negativos para ajustar los modelos.")
    baseline = make_pipeline(
        SimpleImputer(strategy="median", add_indicator=True),
        StandardScaler(),
        LogisticRegression(random_state=42),
    )
    advanced = CatBoostClassifier(
        iterations=200,
        cat_features=TRACKER_FEATURES,
        random_seed=42,
        thread_count=2,
        verbose=False,
        allow_writing_files=False,
    )
    training = features.loc[target.index]
    baseline.fit(training[PAYMENT_FEATURES], target)
    advanced.fit(advanced_inputs(training), target)
    return {"baseline": baseline, "advanced": advanced}


def validate_and_train(
    features: pd.DataFrame, target: pd.Series, rules: BusinessRules, artifact: Path
) -> list[dict]:
    """Ajusta sobre desarrollo; deja las seis semanas oficiales fuera de validación y ajuste."""
    if features.empty:
        raise ValueError("Se requieren cortes para entrenar.")
    development, _ = official_holdout(features.index, rules)
    labeled = target.reindex(development).dropna()
    scores = {"baseline": [], "advanced": []}
    weekly = []
    for train, validation in temporal_splits(labeled.index, rules):
        if labeled.loc[train].nunique() != 2:
            continue
        models = fit_pair(features.loc[train], labeled)
        sample = features.loc[validation]
        probabilities = {
            "baseline": models["baseline"].predict_proba(sample[PAYMENT_FEATURES])[:, 1],
            "advanced": models["advanced"].predict_proba(advanced_inputs(sample))[:, 1],
        }
        row = {"fecha_corte": validation.get_level_values("fecha_corte")[0]}
        for name, probability in probabilities.items():
            scored = (
                labeled.loc[validation].to_frame().assign(probability=probability).reset_index()
            )
            scores[name].append(scored)
            row[name] = recall_at_priority(scored, rules)
        weekly.append(row)
    aggregate = {
        name: recall_at_priority(pd.concat(folds), rules) if folds else None
        for name, folds in scores.items()
    }
    artifact.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(fit_pair(features.loc[labeled.index], labeled), artifact)
    return [{"periodo": "validacion_temporal", **aggregate}, *weekly]
