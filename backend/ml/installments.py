"""Predicción por cuota (regla oficial del 30 nov).

Una fila es una cuota que vence entre 1 y 14 días después de un corte semanal. El resultado es
"atrasada": pagada con 7+ días de atraso o aún impaga. Todo es anterior al vencimiento y al corte:

* Pagos: conocidos hasta el corte inclusive (el Excel incluye el propio 1 nov).
* GPS: estrictamente anterior al vencimiento de la cuota y, como máximo, hasta corte + 7 días
  (cuota del 2 nov -> GPS hasta el 1 nov; del 8 nov -> hasta el 7; del 15 nov -> hasta el 8).
* Población: contratos sin cuotas vencidas hasta corte - 7 días sin completar (incluye
  "Refinanciada"). Es una regla de EXCLUSIÓN; como etiqueta, una cuota refinanciada no se
  considera impaga y se omite.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

from ml.features import (
    GPS_FEATURES,
    PAYMENT_FEATURES,
    gps_features,
    payment_features,
    refinance_reveal,
)
from ml.models import CANDIDATES, Candidate
from ml.preprocessing import BusinessRules
from ml.train import merit, score_metrics

DAY = np.timedelta64(1, "D")
EXTRA_GPS_DAYS = 7
HORIZON_DAYS = 14
KEYS = ["id_contrato", "fecha_corte", "cuota"]
INSTALLMENT_FEATURES = [
    "horizonte_dias",
    "semana_horizonte",
    "dia_semana_venc",
    "cuota_numero",
    "pagada_antes",
    "pago_parcial_antes",
    "dias_pago_adelantado",
    "otra_cuota_pagada_antes",
]
GPS_EXTRA = ["gps_dias_posteriores"]
FEATURE_SETS = {
    "pagos": PAYMENT_FEATURES + INSTALLMENT_FEATURES,
    "pagos_gps": PAYMENT_FEATURES + INSTALLMENT_FEATURES + GPS_FEATURES + GPS_EXTRA,
}


def gps_cutoff(due: pd.Timestamp, cutoff: pd.Timestamp) -> pd.Timestamp:
    """Primer día de GPS NO permitido: min(vencimiento, corte + 8 días)."""
    return min(due, cutoff + timedelta(days=EXTRA_GPS_DAYS + 1))


def eligible_contracts(inst: pd.DataFrame, cutoff: pd.Timestamp, rules: BusinessRules) -> set[str]:
    """Contratos fuera de mora al corte (cuotas hasta corte-7 sin completar, con refinanciadas)."""
    limit = cutoff - timedelta(days=rules.delay_days)
    old = inst[inst.vencimiento <= limit]
    in_default = set(old[~(old.completada <= cutoff)].id_contrato)
    started = set(inst[inst.vencimiento <= cutoff].id_contrato)
    return (started | set(inst.id_contrato)) - in_default


def label(due: pd.Timestamp, done, refinanced: bool, known_until: pd.Timestamp, rules) -> float:
    """1 atrasada, 0 no, NaN si aún no se puede saber o es una cuota refinanciada."""
    if refinanced or due > known_until - timedelta(days=rules.delay_days):
        return np.nan
    if pd.notna(done) and done <= known_until:
        return float((done - due).days >= rules.delay_days)
    return 1.0


def _histories(inst: pd.DataFrame) -> dict:
    result = {}
    for contract, group in inst.sort_values("vencimiento").groupby("id_contrato"):
        result[contract] = {
            "due": group.vencimiento.to_numpy(dtype="datetime64[ns]"),
            "done": group.completada.to_numpy(dtype="datetime64[ns]"),
            "valid": ~group.refinanciada.to_numpy(dtype=bool),
            "reveal": refinance_reveal(group),
            "first": group.primer_pago.to_numpy(dtype="datetime64[ns]"),
            "number": group.cuota.to_numpy(),
            "refinanced": group.refinanciada.to_numpy(dtype=bool),
        }
    return result


def build_rows(
    inst: pd.DataFrame,
    cutoffs: list[pd.Timestamp],
    activity: pd.DataFrame,
    coverage: pd.DataFrame,
    rules: BusinessRules,
    known_until: pd.Timestamp,
    template: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Filas por cuota con variables y etiqueta. `template` fija las cuotas a puntuar."""
    histories = _histories(inst)
    daily = {contract: group for contract, group in activity.groupby("id_contrato")}
    queried = {
        c: g.fecha.to_numpy(dtype="datetime64[ns]") for c, g in coverage.groupby("id_contrato")
    }
    nothing = np.array([], dtype="datetime64[ns]")
    wanted = None
    if template is not None:
        wanted = {(r.id_contrato, int(r.cuota)): r.vencimiento for r in template.itertuples()}
    records = []
    for cutoff in cutoffs:
        eligible = None if wanted is not None else eligible_contracts(inst, cutoff, rules)
        payments_up_to = np.datetime64(cutoff + timedelta(days=1), "ns")
        for contract, h in histories.items():
            if eligible is not None and contract not in eligible:
                continue
            due = h["due"]
            horizon = (due - np.datetime64(cutoff, "ns")) / DAY
            inside = np.flatnonzero((horizon >= 1) & (horizon <= HORIZON_DAYS))
            if wanted is not None:
                inside = [i for i in inside if (contract, int(h["number"][i])) in wanted]
            if not len(inside):
                continue
            base = payment_features(h, payments_up_to, rules)
            paid_before = (h["done"] < payments_up_to) & (h["done"] == h["done"])
            for i in inside:
                due_i = pd.Timestamp(due[i])
                limit = gps_cutoff(due_i, cutoff)
                gps = gps_features(
                    daily.get(contract),
                    queried.get(contract, nothing),
                    np.datetime64(limit, "ns"),
                    rules,
                )
                first = h["first"][i]
                sibling = [j for j in inside if j != i]
                row = {
                    "id_contrato": contract,
                    "fecha_corte": cutoff,
                    "cuota": int(h["number"][i]),
                    "vencimiento": due_i,
                    "limite_gps": limit,
                    "horizonte_dias": float(horizon[i]),
                    "semana_horizonte": float(math.ceil(horizon[i] / 7)),
                    "dia_semana_venc": float(due_i.dayofweek),
                    "cuota_numero": float(h["number"][i]),
                    "pagada_antes": float(paid_before[i]),
                    "pago_parcial_antes": float(
                        first == first and first < payments_up_to and not paid_before[i]
                    ),
                    "dias_pago_adelantado": float((due[i] - first) / DAY)
                    if first == first and first < payments_up_to
                    else np.nan,
                    "otra_cuota_pagada_antes": float(any(paid_before[j] for j in sibling))
                    if sibling
                    else np.nan,
                    "gps_dias_posteriores": float(
                        max(0, (limit - (cutoff + timedelta(days=1))).days)
                    ),
                    "target": label(
                        due_i,
                        h["done"][i] if h["done"][i] == h["done"][i] else pd.NaT,
                        bool(h["refinanced"][i]),
                        known_until,
                        rules,
                    ),
                    **base,
                    **gps,
                }
                records.append(row)
    frame = pd.DataFrame(records)
    # Comparación con la flota del mismo corte (solo datos anteriores a cada cuota).
    # Solo entre cuotas con el mismo límite de GPS: nunca se mezcla un día posterior al vencimiento.
    fleet = frame.groupby(["fecha_corte", "limite_gps"]).km_dia_7d.transform("median")
    frame["km_relativo_flota"] = frame.km_dia_7d / fleet.where(fleet > 0)
    frame["atraso_x_caida_km"] = frame.dias_atraso_actual * (-frame.cambio_km).clip(
        lower=0, upper=1
    )
    return frame.set_index(KEYS)


# ----------------------------------------------------------------------------- evaluación


def recall20(scored: pd.DataFrame, rules: BusinessRules) -> float | None:
    positives = scored.target.sum()
    if not positives:
        return None
    hits = 0
    for _, group in scored.groupby("fecha_corte"):
        top = group.sort_values(
            ["probability", "id_contrato", "cuota"], ascending=[False, True, True]
        )
        hits += top.head(math.ceil(len(group) * rules.priority_fraction)).target.sum()
    return float(hits / positives)


def temporal_folds(rows: pd.DataFrame, rules: BusinessRules, cutoffs: list[pd.Timestamp]):
    """Para cada corte de prueba: entrenar solo con cuotas de cortes previos cuya etiqueta ya era
    definitiva al corte de prueba (vencidas hace 7+ días)."""
    labeled = rows[rows.target.notna()]
    cut = labeled.index.get_level_values("fecha_corte")
    for test_cutoff in cutoffs:
        train = labeled[
            (cut < test_cutoff)
            & (labeled.vencimiento <= test_cutoff - timedelta(days=rules.delay_days))
        ]
        test = labeled[cut == test_cutoff]
        if train.target.nunique() == 2 and len(test) and test.target.sum():
            yield test_cutoff, train, test


def heuristic(features: pd.DataFrame) -> np.ndarray:
    """Regla tradicional de cobranza: atraso vigente y recurrencia; lo ya pagado va al final."""
    return (
        features.dias_atraso_actual.fillna(0) * 10
        + features.atraso_promedio_total.fillna(0)
        + features.tasa_tardias_28d.fillna(0) * 5
        - features.pagada_antes.fillna(0) * 100
    ).to_numpy() / 1000


def evaluate(
    rows: pd.DataFrame,
    rules: BusinessRules,
    development: list[pd.Timestamp],
    holdout: list[pd.Timestamp],
    candidates: list[Candidate],
    log: Callable[[str], None] = lambda _: None,
) -> dict:
    """Mismos pliegues y filas para todos los modelos; selección solo con `development`."""
    folds = {c: (tr, te) for c, tr, te in temporal_folds(rows, rules, development + holdout)}
    table, predictions = [], {}
    for candidate in candidates:
        for name, columns in FEATURE_SETS.items():
            log(f"  {candidate.name} [{name}]")
            parts = {"development": [], "test": []}
            for cutoff, (train, test) in folds.items():
                model = candidate.build().fit(train[columns], train.target.astype(int))
                scored = test[["target", "vencimiento"]].assign(
                    probability=model.predict_proba(test[columns])[:, 1]
                )
                parts["development" if cutoff in development else "test"].append(
                    scored.reset_index()
                )
            entry = {"model": candidate.name, "family": candidate.family, "feature_set": name}
            for period, items in parts.items():
                frame = pd.concat(items, ignore_index=True)
                predictions[candidate.name, name, period] = frame
                entry[period] = score_metrics(frame, rules)
            table.append(entry)
    rule_parts = {"development": [], "test": []}
    for cutoff, (_, test) in folds.items():
        scored = test[["target"]].assign(probability=heuristic(test)).reset_index()
        rule_parts["development" if cutoff in development else "test"].append(scored)
    rule = {p: score_metrics(pd.concat(v, ignore_index=True), rules) for p, v in rule_parts.items()}
    return {"table": table, "rule": rule, "predictions": predictions, "folds": sorted(folds)}


def lift(metrics: dict, base_rate: float) -> float | None:
    return (
        None
        if not metrics["precision_at_20"] or not base_rate
        else metrics["precision_at_20"] / base_rate
    )


def bootstrap_gain(
    base: pd.DataFrame, plus: pd.DataFrame, rules: BusinessRules, rounds: int = 300
) -> dict:
    """Intervalo 95% de la mejora de Recall@20% (remuestreo de contratos)."""
    merged = base.merge(plus[KEYS + ["probability"]], on=KEYS, suffixes=("_base", "_gps"))
    groups = [g for _, g in merged.groupby("id_contrato")]
    random = np.random.default_rng(42)
    deltas = []
    for _ in range(rounds):
        pick = random.integers(0, len(groups), len(groups))
        sample = pd.concat([groups[k].assign(id_contrato=f"{i:05d}") for i, k in enumerate(pick)])
        a = recall20(sample.assign(probability=sample.probability_base), rules)
        b = recall20(sample.assign(probability=sample.probability_gps), rules)
        if a is not None:
            deltas.append(b - a)
    low, high = np.percentile(deltas, [2.5, 97.5])
    return {"low": float(low), "high": float(high), "rounds": len(deltas)}


@dataclass(frozen=True)
class Plan:
    development: list[pd.Timestamp]
    holdout: list[pd.Timestamp]
    training_cutoffs: list[pd.Timestamp]


def default_plan(last_known: date, rules: BusinessRules) -> Plan:
    """Cortes semanales (domingos) cuyas cuotas ya maduraron: vencimiento <= último día - 7."""
    last = pd.Timestamp(last_known)
    cutoffs = [pd.Timestamp("2026-09-06") + timedelta(weeks=k) for k in range(0, 8)]
    usable = [
        c for c in cutoffs if c + timedelta(days=1) <= last - timedelta(days=rules.delay_days)
    ]
    return Plan(usable[3:5], usable[5:], usable)


__all__ = ["CANDIDATES", "FEATURE_SETS", "build_rows", "evaluate", "merit"]
