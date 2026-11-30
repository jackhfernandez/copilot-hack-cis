"""Comparación de modelos tabulares con validación temporal expansiva y purgada."""

from collections.abc import Callable

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from ml.evaluate import priority_size, recall_at_priority, temporal_splits
from ml.features import GPS_FEATURES, PAYMENT_FEATURES
from ml.models import CANDIDATES, Candidate, Ensemble, calibrate, platt
from ml.preprocessing import BusinessRules
from ml.validation import capacity_curve, paired_bootstrap

__all__ = ["CANDIDATES", "FEATURE_SETS", "Candidate", "compare_models", "fit", "folds"]

FEATURE_SETS = {"pagos": PAYMENT_FEATURES, "pagos_gps": PAYMENT_FEATURES + GPS_FEATURES}
# Diagnóstico: uso del vehículo sin historial de pagos (se excluye la interacción con atraso).
GPS_ONLY = [name for name in GPS_FEATURES if name != "atraso_x_caida_km"]


def fit(
    candidate: Candidate,
    features: pd.DataFrame,
    target: pd.Series,
    columns: list[str],
    weekly: pd.DatetimeIndex | None = None,
):
    if weekly is not None and not candidate.daily:
        target = target[target.index.get_level_values("fecha_corte").isin(weekly)]
    return candidate.build().fit(features.loc[target.index, columns], target.astype(int))


def folds(
    index: pd.MultiIndex,
    labeled: pd.Series,
    rules: BusinessRules,
    weekly: pd.DatetimeIndex | None = None,
) -> list[tuple]:
    """Pliegues por corte semanal; el ajuste solo ve etiquetas ya observables en ese corte.

    Los cortes diarios intermedios pueden entrar al ajuste, nunca a la evaluación.
    """
    splits = []
    for train, test in temporal_splits(index, rules):
        if weekly is not None:
            if test[0][1] not in weekly:
                continue
            base = train[train.get_level_values("fecha_corte").isin(weekly)]
        else:
            base = train
        if len(base) and labeled.loc[base].nunique() == 2:
            splits.append((train, test))
    return splits


def out_of_time(
    candidate: Candidate,
    features: pd.DataFrame,
    labeled: pd.Series,
    splits: list[tuple],
    columns: list[str],
    weekly: pd.DatetimeIndex | None = None,
) -> pd.DataFrame:
    scored = []
    for train, test in splits:
        model = fit(candidate, features, labeled.loc[train], columns, weekly)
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


def merit(metrics: dict) -> float:
    """Puntaje de selección: Recall@20% manda; precisión media y Brier desempatan."""
    return (
        (metrics["recall_at_20"] or 0)
        + 0.5 * (metrics["average_precision"] or 0)
        - 0.5 * metrics["brier"]
    )


def compare_models(
    features: pd.DataFrame,
    target: pd.Series,
    rules: BusinessRules,
    test_weeks: int,
    candidates: list[Candidate] = CANDIDATES,
    log: Callable[[str], None] = lambda _: None,
    weekly: pd.DatetimeIndex | None = None,
    ensemble: bool = True,
    excluded: dict | None = None,
) -> dict:
    """Selecciona en cortes de desarrollo; los cortes finales se informan aparte.

    Se comparan los mismos estimadores y las mismas filas con y sin variables GPS.
    """
    everything = target.dropna().astype(int)
    labeled = everything
    if weekly is not None:
        labeled = everything[everything.index.get_level_values("fecha_corte").isin(weekly)]
    all_splits = folds(everything.index, everything, rules, weekly)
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

    candidates = list(candidates)
    table, scores = [], {}

    def evaluate(candidate: Candidate, set_name: str) -> dict:
        log(f"Validando {candidate.name} [{set_name}]")
        columns = FEATURE_SETS[set_name]
        dev = out_of_time(candidate, features, everything, development, columns, weekly)
        final = out_of_time(candidate, features, everything, holdout, columns, weekly)
        scores[candidate.name, set_name] = (dev, final)
        return {
            "model": candidate.name,
            "family": candidate.family,
            "feature_set": set_name,
            "development": score_metrics(dev, rules),
            "test": score_metrics(final, rules),
        }

    for candidate in candidates:
        for set_name in FEATURE_SETS:
            table.append(evaluate(candidate, set_name))

    if ensemble and len({c.family for c in candidates}) >= 3:
        # Mejor candidato de cada una de las tres mejores familias según desarrollo.
        best_by_family: dict[str, tuple[float, str]] = {}
        for row in table:
            value = merit(row["development"])
            if value > best_by_family.get(row["family"], (-np.inf, ""))[0]:
                best_by_family[row["family"]] = (value, row["model"])
        names = [name for _, name in sorted(best_by_family.values(), reverse=True)[:3]]
        members = [c for c in candidates if c.name in names]
        blend = Candidate(
            "ensamble_top3",
            "Ensamble",
            lambda: Ensemble([member.build for member in members]),
            sum(member.daily for member in members) >= 2,
        )
        candidates.append(blend)
        for set_name in FEATURE_SETS:
            table.append(evaluate(blend, set_name))

    order = {candidate.name: i for i, candidate in enumerate(candidates)}

    def beats_singles(row: dict) -> bool:
        """El ensamble solo se acepta si gana en la mayoría de cortes de desarrollo."""
        if row["family"] != "Ensamble":
            return True
        singles = [
            r
            for r in table
            if r["feature_set"] == row["feature_set"] and r["family"] != "Ensamble"
        ]
        best = max(singles, key=lambda r: merit(r["development"]))
        mine = weekly_recall(scores[row["model"], row["feature_set"]][0], rules)
        theirs = weekly_recall(scores[best["model"], row["feature_set"]][0], rules)
        wins = sum((mine[c][0] or 0) >= (theirs[c][0] or 0) for c in mine)
        return wins > len(mine) / 2

    def best_row(set_name: str) -> dict:
        rows = [r for r in table if r["feature_set"] == set_name and beats_singles(r)]
        return max(
            rows, key=lambda r: (round(merit(r["development"]), 6), -order[r["model"]])
        )

    advanced = best_row("pagos_gps")
    payment = best_row("pagos")
    best = candidates[order[advanced["model"]]]
    # El modelo operativo usa GPS solo si en desarrollo mejora frente a usar solo pagos.
    gps_helps = merit(advanced["development"]) > merit(payment["development"])
    chosen = advanced if gps_helps else payment
    final_candidate = candidates[order[chosen["model"]]]
    final_set = chosen["feature_set"]

    every = {
        set_name: pd.concat(scores[best.name, set_name], ignore_index=True)
        for set_name in FEATURE_SETS
    }
    rule_scores = pd.concat(
        [
            heuristic_scores(features, everything, development),
            heuristic_scores(features, everything, holdout),
        ],
        ignore_index=True,
    )
    operative = pd.concat(scores[final_candidate.name, final_set], ignore_index=True)
    heuristic = {
        "development": score_metrics(heuristic_scores(features, everything, development), rules),
        "test": score_metrics(heuristic_scores(features, everything, holdout), rules),
        "all": score_metrics(rule_scores, rules),
    }
    base_weeks = weekly_recall(every["pagos"], rules)
    advanced_weeks = weekly_recall(every["pagos_gps"], rules)
    rule_weeks = weekly_recall(rule_scores, rules)
    operative_weeks = weekly_recall(operative, rules)
    weekly_rows = [
        {
            "cutoff": cutoff.date().isoformat(),
            "period": "prueba" if cutoff >= test_start else "desarrollo",
            "positives": positives,
            "baseline_recall": recall,
            "advanced_recall": advanced_weeks[cutoff][0],
            "rule_recall": rule_weeks[cutoff][0],
            "operative_recall": operative_weeks[cutoff][0],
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
    # Sensibilidad: el aporte de GPS en cada candidato, no solo en el ganador.
    deltas = []
    for candidate in candidates:
        values = [
            recall_at_priority(pd.concat(scores[candidate.name, name]), rules)
            for name in FEATURE_SETS
        ]
        if None not in values:
            deltas.append({"model": candidate.name, "delta": values[1] - values[0]})

    # Selección anidada: en cada corte se elige solo con cortes anteriores ya observables.
    # Quedan fuera los candidatos optimizados (y el ensamble que puede contenerlos), porque sus
    # parámetros se ajustaron viendo esos mismos cortes.
    plain = [
        key for key in scores if not key[0].startswith(("optuna_", "ensamble"))
    ]
    nested, nested_payments = [], []
    for position, cutoff in enumerate(cutoffs):
        past = [
            c for c in cutoffs[:position] if c + pd.Timedelta(days=rules.horizon_days) <= cutoff
        ]
        if not past:
            continue

        def history(key, past=past):
            frame = pd.concat(scores[key], ignore_index=True)
            return merit(score_metrics(frame[frame.fecha_corte.isin(past)], rules))

        for chosen_rows, options in (
            (nested, plain),
            (nested_payments, [key for key in plain if key[1] == "pagos"]),
        ):
            frame = pd.concat(scores[max(options, key=history)], ignore_index=True)
            chosen_rows.append(frame[frame.fecha_corte == cutoff])
    nested_scores = pd.concat(nested, ignore_index=True) if nested else None
    nested_report = None
    if nested_scores is not None:
        same_rows = rule_scores[rule_scores.fecha_corte.isin(nested_scores.fecha_corte)]
        nested_report = {
            "model": score_metrics(nested_scores, rules),
            "rule": score_metrics(same_rows, rules),
            "cutoffs": int(nested_scores.fecha_corte.nunique()),
        }

    # Calibración: se ajusta en desarrollo y solo se aplica si mejora el Brier posterior.
    dev_scores, test_scores = scores[final_candidate.name, final_set]
    calibration = {"applied": False, "brier_before": None, "brier_after": None}
    if dev_scores.target.nunique() == 2:
        slope, intercept = platt(dev_scores.probability, dev_scores.target)
        before = float(brier_score_loss(test_scores.target, test_scores.probability))
        after = float(
            brier_score_loss(
                test_scores.target, calibrate(test_scores.probability, slope, intercept)
            )
        )
        calibration = {
            "applied": slope > 0 and after < before - 0.001,
            "brier_before": before,
            "brier_after": after,
        }
        if calibration["applied"]:
            full = platt(operative.probability, operative.target)
            calibration["slope"], calibration["intercept"] = full

    log("Diagnóstico solo GPS e intervalos")
    only = [
        score_metrics(
            out_of_time(best, features, everything, split, GPS_ONLY, weekly), rules
        )
        for split in (development, holdout)
    ]
    payments_best = pd.concat(scores[payment["model"], "pagos"], ignore_index=True)
    uncertainty = {
        "gps_same_model": paired_bootstrap(every["pagos"], every["pagos_gps"], rules),
        "gps_same_model_weeks": paired_bootstrap(
            every["pagos"], every["pagos_gps"], rules, resample_cutoffs=True
        ),
        "operative_vs_rule": paired_bootstrap(rule_scores, operative, rules),
        "operative_vs_rule_weeks": paired_bootstrap(
            rule_scores, operative, rules, resample_cutoffs=True
        ),
        "operative_vs_rule_test": paired_bootstrap(
            heuristic_scores(features, everything, holdout), test_scores, rules
        ),
    }
    # La curva de capacidad usa la selección anidada: la estimación menos optimista disponible.
    if nested_scores is not None:
        strategies = {
            "model": nested_scores,
            "rule": rule_scores[rule_scores.fecha_corte.isin(nested_scores.fecha_corte)],
            "payments": pd.concat(nested_payments, ignore_index=True),
        }
    else:
        strategies = {"model": operative, "rule": rule_scores, "payments": payments_best}
    if nested_scores is not None:
        uncertainty["nested_vs_rule"] = paired_bootstrap(
            strategies["rule"], nested_scores, rules
        )
    # Sensibilidad al denominador del 20%: solo elegibles frente a toda la cartera (los ya
    # morosos cuentan para el cupo, pero nunca se marcan ni suman atrasos nuevos).
    denominators = []
    if excluded:
        pairs = [("regla en prueba", heuristic_scores(features, everything, holdout)),
                 ("modelo operativo en prueba", test_scores)]
        if nested_scores is not None:
            pairs = [("regla (selección anidada)", strategies["rule"]),
                     ("modelo (selección anidada)", nested_scores), *pairs]
        for name, frame in pairs:
            ordered = frame.sort_values(["probability", "id_contrato"], ascending=[False, True])
            hits = marked = eligible = 0
            for cutoff, group in ordered.groupby("fecha_corte"):
                size = priority_size(
                    len(group) + excluded.get(cutoff, 0), rules.priority_fraction
                )
                size = min(size, len(group))
                hits += int(group.head(size).target.sum())
                marked += size
                eligible += len(group)
            denominators.append(
                {
                    "strategy": name,
                    "eligible_only": recall_at_priority(frame, rules),
                    "all_contracts": float(hits / frame.target.sum()),
                    "eligible_share_marked": marked / eligible,
                }
            )
    return {
        "denominators": denominators,
        "table": table,
        "heuristic": heuristic,
        "weekly": weekly_rows,
        "gps_comparison": {
            "model": best.name,
            "family": best.family,
            **same,
            "interval": uncertainty["gps_same_model"],
            "by_model": deltas,
        },
        "selected": {"model": final_candidate.name, "feature_set": final_set},
        "operative": {
            "development": score_metrics(dev_scores, rules),
            "test": score_metrics(test_scores, rules),
            "all": score_metrics(operative, rules),
        },
        "best_payments": payment["model"],
        "diagnostics": {"gps_only": {"development": only[0], "test": only[1]}},
        "nested": nested_report,
        "uncertainty": uncertainty,
        "calibration": calibration,
        "capacity": capacity_curve(strategies),
        "test_weeks": test_weeks,
        "development_cutoffs": [str(split[1][0][1].date()) for split in development],
        "test_cutoffs": [str(split[1][0][1].date()) for split in holdout],
        "final_candidate": final_candidate,
        "candidates": candidates,
        "labeled": labeled,
        "training_target": everything,
    }
