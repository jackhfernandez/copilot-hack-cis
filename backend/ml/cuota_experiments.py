"""Experimentos dirigidos del modelo por cuota (ranking, ensamble, especialización por semana).

Mismas filas, cortes, purga y métrica que `ml.installments.evaluate`. Los pesos y la selección
usan SOLO los cortes de desarrollo; la prueba únicamente se informa (y ya había sido examinada).
No descarga datos ni modifica los CSV de entrega.
"""

import json

import numpy as np
import pandas as pd
from catboost import CatBoostRanker, Pool
from sklearn.metrics import average_precision_score

from app.config import private_dir
from ml import installments as ins
from ml.cuotas import CUTOFF, RECALL_STEP, merged_telemetry, selection_key
from ml.data import load_installments
from ml.models import build
from ml.policy import business_rules

SEED = 42


def _fit_predict(kind: str, train: pd.DataFrame, test: pd.DataFrame, columns: list[str]):
    y = train.target.astype(int)
    if kind == "logistica":
        return (
            build("logistica", {"C": 0.1}).fit(train[columns], y).predict_proba(test[columns])[:, 1]
        )
    if kind == "catboost":
        return (
            build("catboost", {"depth": 5})
            .fit(train[columns], y)
            .predict_proba(test[columns])[:, 1]
        )
    if kind == "ranker":
        ordered = train.sort_index(level="fecha_corte")
        groups = ordered.index.get_level_values("fecha_corte").astype("int64")
        pool = Pool(ordered[columns], ordered.target.astype(int), group_id=np.asarray(groups))
        model = CatBoostRanker(
            loss_function="YetiRank",
            iterations=250,
            depth=5,
            learning_rate=0.03,
            random_seed=SEED,
            thread_count=4,
            verbose=False,
            allow_writing_files=False,
        ).fit(pool)
        return model.predict(test[columns])
    if kind == "por_semana":
        out = pd.Series(0.0, index=test.index)
        for week in (1.0, 2.0):
            tr, te = train[train.semana_horizonte == week], test[test.semana_horizonte == week]
            if len(te) and tr.target.nunique() == 2:
                model = build("logistica", {"C": 0.1}).fit(tr[columns], tr.target.astype(int))
                out.loc[te.index] = model.predict_proba(te[columns])[:, 1]
        return out.to_numpy()
    raise ValueError(kind)


def rank_normalize(values: np.ndarray) -> np.ndarray:
    return pd.Series(values).rank(pct=True).to_numpy()


def main() -> None:
    data = private_dir()
    rules = business_rules()
    installments, _ = load_installments(data / "millennium-cuotas-y-pagos-1nov.xlsx")
    activity, coverage, _ = merged_telemetry(data, sorted(installments.id_contrato.unique()))
    plan = ins.default_plan(CUTOFF.date(), rules)
    rows = ins.build_rows(installments, plan.training_cutoffs, activity, coverage, rules, CUTOFF)
    folds = {
        c: (tr, te)
        for c, tr, te in ins.temporal_folds(rows, rules, plan.development + plan.holdout)
    }
    pagos, con_gps = ins.FEATURE_SETS["pagos"], ins.FEATURE_SETS["pagos_gps"]
    scores: dict[str, dict[pd.Timestamp, pd.DataFrame]] = {}

    def run(name: str, kind: str, columns: list[str]):
        scores[name] = {}
        for cutoff, (train, test) in folds.items():
            value = _fit_predict(kind, train, test, columns)
            scores[name][cutoff] = test[["target"]].assign(probability=value).reset_index()
        print("  listo:", name, flush=True)

    run("logistica_pagos", "logistica", pagos)
    run("catboost_pagos", "catboost", pagos)
    run("catboost_pagos_gps", "catboost", con_gps)
    run("ranker_pagos", "ranker", pagos)
    run("ranker_pagos_gps", "ranker", con_gps)
    run("logistica_por_semana", "por_semana", pagos)
    # Ensamble de rangos (logística + CatBoost); el peso se elige con desarrollo.
    for weight in (0.25, 0.5, 0.75):
        name = f"ensamble_w{weight}"
        scores[name] = {}
        for cutoff in folds:
            a, b = scores["logistica_pagos"][cutoff], scores["catboost_pagos"][cutoff]
            blend = a.copy()
            blend["probability"] = weight * rank_normalize(a.probability.to_numpy()) + (
                1 - weight
            ) * rank_normalize(b.probability.to_numpy())
            scores[name][cutoff] = blend

    def evaluate(name: str, cutoffs: list) -> dict:
        frame = pd.concat(
            [scores[name][c] for c in cutoffs if c in scores[name]], ignore_index=True
        )
        recall = ins.recall20(frame, rules)
        ap = float(average_precision_score(frame.target, frame.probability))
        return {
            "recall_at_20": recall,
            "average_precision": ap,
            "brier": 0.0,
            "positives": int(frame.target.sum()),
            "rows": len(frame),
        }

    table = {
        name: {
            "development": evaluate(name, plan.development),
            "test": evaluate(name, plan.holdout),
        }
        for name in scores
    }
    stable = "logistica_pagos"
    chosen = max(
        (n for n in table if "gps" not in n), key=lambda n: selection_key(table[n]["development"])
    )
    verdict = {
        "estable": stable,
        "mejor_en_desarrollo_sin_gps": chosen,
        "supera_al_estable_en_desarrollo": selection_key(table[chosen]["development"])
        > selection_key(table[stable]["development"]),
        "paso_recall": RECALL_STEP,
        "nota": "Solo el desarrollo decide; la prueba ya fue examinada (no independiente).",
    }
    out = data / "salidas" / "cuotas_experimentos.json"
    out.write_text(
        json.dumps({"tabla": table, "veredicto": verdict}, indent=1, default=float),
        encoding="utf-8",
    )
    for name, row in table.items():
        print(
            f"{name:24s} dev {row['development']['recall_at_20']:.3f} "
            f"prueba {row['test']['recall_at_20']:.3f}"
        )
    print(verdict)


if __name__ == "__main__":
    main()
