"""Estimadores candidatos: familias, conjuntos de variables, combinación y calibración."""

import os
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from catboost import CatBoostClassifier
from sklearn.ensemble import (
    ExtraTreesClassifier,
    HistGradientBoostingClassifier,
    RandomForestClassifier,
)
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

SEED = 42
# Como máximo la mitad de los núcleos lógicos.
THREADS = max(1, min(8, (os.cpu_count() or 2) // 2))

FAMILIES = {
    "logistica": "Regresión logística",
    "bosque": "Random Forest",
    "extra": "Extra Trees",
    "hist": "HistGradientBoosting",
    "catboost": "CatBoost",
    "lightgbm": "LightGBM",
    "xgboost": "XGBoost",
}


def _imputed(estimator):
    # El imputador conserva el indicador de faltante: sin señal no equivale a cero.
    return make_pipeline(
        SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True), estimator
    )


def build(family: str, params: dict):
    """Crea un estimador sin entrenar a partir de su familia y parámetros."""
    options = dict(params)
    if family == "logistica":
        return make_pipeline(
            SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
            StandardScaler(),
            LogisticRegression(max_iter=3000, random_state=SEED, **options),
        )
    if family in ("bosque", "extra"):
        cls = RandomForestClassifier if family == "bosque" else ExtraTreesClassifier
        options = {"n_estimators": 300, "min_samples_leaf": 10, "max_features": "sqrt"} | options
        return _imputed(cls(random_state=SEED, n_jobs=THREADS, **options))
    if family == "hist":
        options = {"learning_rate": 0.03, "max_iter": 150, "min_samples_leaf": 25} | options
        return _imputed(HistGradientBoostingClassifier(random_state=SEED, **options))
    if family == "catboost":
        options = {"iterations": 250, "learning_rate": 0.03, "l2_leaf_reg": 6} | options
        return CatBoostClassifier(
            random_seed=SEED,
            thread_count=THREADS,
            verbose=False,
            allow_writing_files=False,
            **options,
        )
    if family == "lightgbm":
        from lightgbm import LGBMClassifier

        options = {"n_estimators": 200, "learning_rate": 0.02, "num_leaves": 7} | options
        return LGBMClassifier(
            random_state=SEED,
            n_jobs=THREADS,
            verbose=-1,
            deterministic=True,
            force_col_wise=True,
            subsample_freq=1,
            **options,
        )
    if family == "xgboost":
        from xgboost import XGBClassifier

        options = {"n_estimators": 200, "learning_rate": 0.02, "max_depth": 3} | options
        return XGBClassifier(
            random_state=SEED, n_jobs=THREADS, eval_metric="logloss", tree_method="hist", **options
        )
    raise ValueError(f"Familia de modelo desconocida: {family}")


@dataclass(frozen=True)
class Candidate:
    name: str
    family: str
    build: Callable
    # Con `daily` el ajuste usa además cortes diarios intermedios (más filas, misma regla).
    daily: bool = False


def candidate(name: str, family: str, params: dict | None = None, daily: bool = False):
    chosen = dict(params or {})
    return Candidate(name, FAMILIES[family], lambda: build(family, chosen), daily)


CANDIDATES = [
    candidate("logistica_c0.1", "logistica", {"C": 0.1}),
    candidate("logistica_c1", "logistica", {"C": 1.0}),
    candidate("bosque_d4", "bosque", {"max_depth": 4}),
    candidate("bosque_d7", "bosque", {"max_depth": 7}),
    candidate("extra_d6", "extra", {"max_depth": 6}),
    candidate("hist_d2", "hist", {"max_depth": 2, "l2_regularization": 2.0}),
    candidate("hist_d4", "hist", {"max_depth": 4, "l2_regularization": 2.0}),
    candidate("catboost_d3", "catboost", {"depth": 3}),
    candidate("catboost_d5", "catboost", {"depth": 5}),
    candidate("lightgbm_base", "lightgbm", {"min_child_samples": 40, "reg_lambda": 5.0}),
    candidate("xgboost_base", "xgboost", {"min_child_weight": 8, "reg_lambda": 5.0}),
]


class Ensemble:
    """Promedio simple de probabilidades de varios estimadores."""

    explain_by_occlusion = True

    def __init__(self, builders: list[Callable]):
        self.builders = builders

    def fit(self, features, target):
        self.members = [builder().fit(features, target) for builder in self.builders]
        return self

    def __getstate__(self):
        # Los constructores no se guardan: el modelo ajustado solo necesita sus miembros.
        return {"members": self.members}

    def predict_proba(self, features):
        return np.mean([member.predict_proba(features) for member in self.members], axis=0)


class Calibrated:
    """Calibración de Platt (monótona: no cambia el orden de riesgo)."""

    def __init__(self, estimator, slope: float, intercept: float):
        self.estimator, self.slope, self.intercept = estimator, slope, intercept

    @property
    def estimator_for_explanation(self):
        return self.estimator

    def predict_proba(self, features):
        p = calibrate(self.estimator.predict_proba(features)[:, 1], self.slope, self.intercept)
        return np.column_stack([1 - p, p])


def logit(probability) -> np.ndarray:
    clipped = np.clip(np.asarray(probability, dtype=float), 1e-5, 1 - 1e-5)
    return np.log(clipped / (1 - clipped))


def calibrate(probability, slope: float, intercept: float) -> np.ndarray:
    return 1 / (1 + np.exp(-(slope * logit(probability) + intercept)))


def platt(probability, target) -> tuple[float, float]:
    model = LogisticRegression(C=1e6, max_iter=1000)
    model.fit(logit(probability).reshape(-1, 1), np.asarray(target, dtype=int))
    return float(model.coef_[0, 0]), float(model.intercept_[0])
