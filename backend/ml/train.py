"""Comparación de modelos tabulares con validación temporal expansiva y purgada."""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from ml.evaluate import priority_size, recall_at_priority, temporal_splits
from ml.features import GPS_FEATURES, PAYMENT_FEATURES
from ml.preprocessing import BusinessRules

SEED = 42
FEATURE_SETS = {"pagos": PAYMENT_FEATURES, "pagos_gps": PAYMENT_FEATURES + GPS_FEATURES}


def _logistic(c: float):
    return make_pipeline(
        SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
        StandardScaler(),
        LogisticRegression(C=c, max_iter=3000, random_state=SEED),
    )


def _forest(depth: int):
    return make_pipeline(
        SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
        RandomForestClassifier(
            n_estimators=300,
            max_depth=depth,
            min_samples_leaf=10,
            max_features="sqrt",
            random_state=SEED,
            n_jobs=2,
        ),
    )


def _boosting(depth: int):
    # El imputador evita fallos cuando una variable GPS aún no tiene historia en un pliegue.
    return make_pipeline(
        SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
        HistGradientBoostingClassifier(
            learning_rate=0.03,
            max_depth=depth,
            max_iter=150,
            min_samples_leaf=25,
            l2_regularization=2.0,
            random_state=SEED,
        ),
    )


def _catboost(depth: int):
    return CatBoostClassifier(
        iterations=250,
        depth=depth,
        learning_rate=0.03,
        l2_leaf_reg=6,
        random_seed=SEED,
        thread_count=4,
        verbose=False,
        allow_writing_files=False,
    )


@dataclass(frozen=True)
class Candidate:
    name: str
    family: str
    build: Callable


CANDIDATES = [
    Candidate("logistica_c0.1", "Regresión logística", lambda: _logistic(0.1)),
    Candidate("logistica_c1", "Regresión logística", lambda: _logistic(1.0)),
    Candidate("bosque_d4", "Random Forest", lambda: _forest(4)),
    Candidate("bosque_d7", "Random Forest", lambda: _forest(7)),
    Candidate("hist_d2", "HistGradientBoosting", lambda: _boosting(2)),
    Candidate("hist_d4", "HistGradientBoosting", lambda: _boosting(4)),
    Candidate("catboost_d3", "CatBoost", lambda: _catboost(3)),
    Candidate("catboost_d5", "CatBoost", lambda: _catboost(5)),
]


def fit(candidate: Candidate, features: pd.DataFrame, target: pd.Series, columns: list[str]):
    return candidate.build().fit(features.loc[target.index, columns], target.astype(int))


def folds(index: pd.MultiIndex, labeled: pd.Series, rules: BusinessRules) -> list[tuple]:
    """Pliegues con entrenamiento cuyas etiquetas terminan antes del corte evaluado."""
    return [
        (train, test)
        for train, test in temporal_splits(index, rules)
        if labeled.loc[train].nunique() == 2
    ]


def out_of_time(
    candidate: Candidate,
    features: pd.DataFrame,
    labeled: pd.Series,
    splits: list[tuple],
    columns: list[str],
) -> pd.DataFrame:
    scored = []
    for train, test in splits:
        model = fit(candidate, features, labeled.loc[train], columns)
        scored.append(
            labeled.loc[test]
            .astype(int)
            .to_frame("target")
            .assign(probability=model.predict_proba(features.loc[test, columns])[:, 1])
            .reset_index()
        )
    return pd.concat(scored, ignore_index=True)


def heuristic_scores(features: pd.DataFrame, labeled: pd.Series, splits: list[tuple]):
    """Referencia sin ML: ordenar por atraso actual y luego por historial reciente."""
    index = splits[0][1].append([test for _, test in splits[1:]])
    sample = features.loc[index]
    score = (
        sample.dias_atraso_actual.fillna(0) * 10
        + sample.tasa_tardias_28d.fillna(0)
        + sample.tasa_tardias_total.fillna(0) * 0.5
    ) / 100
    return labeled.loc[index].astype(int).to_frame("target").assign(probability=score).reset_index()


def score_metrics(scored: pd.DataFrame, rules: BusinessRules) -> dict:
    recall = recall_at_priority(scored, rules)
    both = scored.target.nunique() == 2
    probability = scored.probability.clip(0, 1)
    selected = sum(
        priority_size(len(group), rules.priority_fraction)
        for _, group in scored.groupby("fecha_corte")
    )
    hits = 0 if recall is None else recall * scored.target.sum()
    return {
        "recall_at_20": recall,
        "precision_at_20": float(hits / selected) if selected else None,
        "average_precision": float(average_precision_score(scored.target, probability))
        if both
        else None,
        "roc_auc": float(roc_auc_score(scored.target, probability)) if both else None,
        "brier": float(brier_score_loss(scored.target, probability)),
        "rows": int(len(scored)),
        "positives": int(scored.target.sum()),
    }


def weekly_recall(scored: pd.DataFrame, rules: BusinessRules) -> dict:
    return {
        cutoff: (recall_at_priority(group, rules), int(group.target.sum()))
        for cutoff, group in scored.groupby("fecha_corte")
    }


def bootstrap_delta(
    base: pd.DataFrame, advanced: pd.DataFrame, rules: BusinessRules, rounds: int = 400
) -> dict | None:
    """Intervalo 95% de la mejora, remuestreando contratos completos."""
    merged = base.merge(
        advanced[["id_contrato", "fecha_corte", "probability"]],
        on=["id_contrato", "fecha_corte"],
        suffixes=("_base", "_adv"),
    )
    groups = [group for _, group in merged.groupby("id_contrato")]
    random = np.random.default_rng(SEED)
    deltas = []
    for _ in range(rounds):
        picks = random.integers(0, len(groups), len(groups))
        sample = pd.concat(
            [groups[pick].assign(id_contrato=f"{i:06d}") for i, pick in enumerate(picks)],
            ignore_index=True,
        )
        first = recall_at_priority(sample.assign(probability=sample.probability_base), rules)
        second = recall_at_priority(sample.assign(probability=sample.probability_adv), rules)
        if first is not None:
            deltas.append(second - first)
    if not deltas:
        return None
    low, high = np.percentile(deltas, [2.5, 97.5])
    return {"low": float(low), "high": float(high), "rounds": len(deltas)}


def compare_models(
    features: pd.DataFrame,
    target: pd.Series,
    rules: BusinessRules,
    test_weeks: int,
    candidates: list[Candidate] = CANDIDATES,
    log: Callable[[str], None] = lambda _: None,
) -> dict:
    """Selecciona en cortes de desarrollo y confirma una sola vez en los cortes finales.

    Se comparan los mismos estimadores y las mismas filas con y sin variables GPS.
    """
    labeled = target.dropna().astype(int)
    all_splits = folds(labeled.index, labeled, rules)
    cutoffs = sorted({test[0][1] for _, test in all_splits})
    if len(cutoffs) < 2:
        raise ValueError(
            "No hay suficientes cortes etiquetados para validar en el tiempo "
            "(se necesitan al menos dos con entrenamiento previo purgado)."
        )
    test_weeks = max(1, min(test_weeks, len(cutoffs) - 1))
    test_start = cutoffs[-test_weeks]
    development = [split for split in all_splits if split[1][0][1] < test_start]
    holdout = [split for split in all_splits if split[1][0][1] >= test_start]

    table, scores = [], {}
    for candidate in candidates:
        for set_name, columns in FEATURE_SETS.items():
            log(f"Validando {candidate.name} [{set_name}]")
            dev = out_of_time(candidate, features, labeled, development, columns)
            final = out_of_time(candidate, features, labeled, holdout, columns)
            scores[candidate.name, set_name] = (dev, final)
            table.append(
                {
                    "model": candidate.name,
                    "family": candidate.family,
                    "feature_set": set_name,
                    "development": score_metrics(dev, rules),
                    "test": score_metrics(final, rules),
                }
            )

    def merit(row: dict) -> tuple:
        # Solo desarrollo: Recall@20%, luego precisión media; empata a favor del más simple.
        metrics = row["development"]
        return (
            round(metrics["recall_at_20"] or 0, 6),
            round(metrics["average_precision"] or 0, 6),
            -candidates_order[row["model"]],
        )

    candidates_order = {candidate.name: i for i, candidate in enumerate(candidates)}
    advanced_rows = [row for row in table if row["feature_set"] == "pagos_gps"]
    best_row = max(advanced_rows, key=merit)
    best = candidates[candidates_order[best_row["model"]]]
    payment_row = max((row for row in table if row["feature_set"] == "pagos"), key=merit)
    # El modelo operativo usa GPS solo si en desarrollo mejora frente a usar solo pagos.
    gps_helps = merit(best_row)[:2] > merit(payment_row)[:2]
    final_candidate = best if gps_helps else candidates[candidates_order[payment_row["model"]]]
    final_set = "pagos_gps" if gps_helps else "pagos"

    every = {
        set_name: pd.concat(scores[best.name, set_name], ignore_index=True)
        for set_name in FEATURE_SETS
    }
    heuristic = {
        "development": score_metrics(heuristic_scores(features, labeled, development), rules),
        "test": score_metrics(heuristic_scores(features, labeled, holdout), rules),
    }
    base_weeks = weekly_recall(every["pagos"], rules)
    advanced_weeks = weekly_recall(every["pagos_gps"], rules)
    weekly = [
        {
            "cutoff": cutoff.date().isoformat(),
            "period": "prueba" if cutoff >= test_start else "desarrollo",
            "positives": positives,
            "baseline_recall": recall,
            "advanced_recall": advanced_weeks[cutoff][0],
        }
        for cutoff, (recall, positives) in base_weeks.items()
        if recall is not None
    ]
    same = {
        set_name: {
            "development": score_metrics(scores[best.name, set_name][0], rules),
            "test": score_metrics(scores[best.name, set_name][1], rules),
            "all": score_metrics(every[set_name], rules),
        }
        for set_name in FEATURE_SETS
    }
    # Sensibilidad: el aporte de GPS en cada familia, no solo en la ganadora.
    deltas = []
    for candidate in candidates:
        values = [
            recall_at_priority(pd.concat(scores[candidate.name, name]), rules)
            for name in FEATURE_SETS
        ]
        if None not in values:
            deltas.append({"model": candidate.name, "delta": values[1] - values[0]})
    return {
        "table": table,
        "heuristic": heuristic,
        "weekly": weekly,
        "gps_comparison": {
            "model": best.name,
            "family": best.family,
            **same,
            "interval": bootstrap_delta(every["pagos"], every["pagos_gps"], rules),
            "by_model": deltas,
        },
        "selected": {"model": final_candidate.name, "feature_set": final_set},
        "test_weeks": test_weeks,
        "development_cutoffs": [str(split[1][0][1].date()) for split in development],
        "test_cutoffs": [str(split[1][0][1].date()) for split in holdout],
        "final_candidate": final_candidate,
        "labeled": labeled,
    }
