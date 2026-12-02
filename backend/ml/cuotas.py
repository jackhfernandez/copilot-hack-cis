"""Entregable por cuota: datos privados -> modelo -> predicciones_cuota.csv."""

import json
import math
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ml import installments as ins
from ml.batch import load_aggregates
from ml.data import load_installments
from ml.features import GPS_FEATURES, gps_features
from ml.models import candidate
from ml.policy import business_rules, load_policy, recommend
from ml.predict import contributions, factors
from ml.submission import write_submission

CUTOFF = pd.Timestamp("2026-11-01")
RECALL_STEP = 0.005  # diferencias de Recall@20% menores a 0,5 pp se consideran empate


def selection_key(scores: dict) -> tuple:
    """Criterio de selección SOLO con cortes de desarrollo.

    Primero Recall@20% (métrica oficial); en empate técnico, Average Precision y luego Brier.
    """
    return (
        round((scores["recall_at_20"] or 0) / RECALL_STEP),
        scores["average_precision"] or 0,
        -scores["brier"],
    )


FAST = [
    candidate("logistica_c0.1", "logistica", {"C": 0.1}),
    candidate("logistica_c1", "logistica", {"C": 1.0}),
    candidate("bosque_d4", "bosque", {"max_depth": 4}),
    candidate("extra_d6", "extra", {"max_depth": 6}),
    candidate("hist_d2", "hist", {"max_depth": 2, "l2_regularization": 2.0}),
    candidate("catboost_d3", "catboost", {"depth": 3}),
    candidate("catboost_d5", "catboost", {"depth": 5}),
]


def read_template(path: Path, mapping: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    raw = pd.read_csv(path, dtype=str, encoding="utf-8-sig", keep_default_na=False)
    expected = [mapping[k] for k in ("id_contrato", "cuota", "vencimiento", "probabilidad")]
    if list(raw.columns) != expected:
        raise ValueError(f"La plantilla por cuota debe tener las columnas {expected}.")
    keys = pd.DataFrame(
        {
            "id_contrato": raw[mapping["id_contrato"]].str.strip(),
            "cuota": raw[mapping["cuota"]].astype(int),
            "vencimiento": pd.to_datetime(raw[mapping["vencimiento"]]),
        }
    )
    if keys.duplicated(["id_contrato", "cuota"]).any() or keys.isna().any().any():
        raise ValueError("La plantilla por cuota tiene claves vacías o duplicadas.")
    return raw, keys


def validate_csv(template: Path, submission: Path, mapping: dict) -> list[str]:
    """Problemas del CSV por cuota (vacío si es válido). No muestra registros."""
    raw, _ = read_template(template, mapping)
    out = pd.read_csv(submission, dtype=str, encoding="utf-8-sig", keep_default_na=False)
    if list(out.columns) != list(raw.columns):
        return ["Columnas u orden distintos a la plantilla."]
    if len(out) != len(raw):
        return [f"Filas: plantilla {len(raw)}, entrega {len(out)}."]
    problems = []
    key = [c for c in raw.columns if c != mapping["probabilidad"]]
    if not out[key].equals(raw[key]):
        problems.append("Identificadores, fechas u orden distintos a la plantilla.")
    if out.duplicated(key).any():
        problems.append("Hay filas duplicadas.")
    probability = pd.to_numeric(out[mapping["probabilidad"]], errors="coerce")
    if probability.isna().any() or not np.isfinite(probability).all():
        problems.append("Hay probabilidades vacías o no numéricas.")
    elif (probability < 0).any() or (probability > 1).any():
        problems.append("Hay probabilidades fuera de [0, 1].")
    return problems


def merged_telemetry(data: Path, contracts: list[str]):
    """Septiembre-octubre y la semana nueva viven en carpetas distintas; solo se unen aquí."""
    old = load_aggregates(data / "agregados_gps", contracts)
    new_dir = data / "gps_semana2" / "agregados"
    new = (
        load_aggregates(new_dir, contracts)
        if new_dir.is_dir()
        else (old[0].iloc[:0], old[1].iloc[:0])
    )
    activity = pd.concat([old[0], new[0]], ignore_index=True).drop_duplicates(
        ["id_contrato", "fecha"]
    )
    coverage = pd.concat([old[1], new[1]], ignore_index=True).drop_duplicates()
    return activity, coverage, new[1].id_contrato.nunique()


def context_signals(daily, queried, rules) -> dict:
    """Evidencia GPS que se muestra: solo días anteriores al corte (disponible al contactar)."""
    if queried is None:
        queried = np.array([], dtype="datetime64[ns]")
    return gps_features(daily, queried, np.datetime64(CUTOFF, "ns"), rules)


def scoring_records(
    model, ordered, columns, labeled, probability, rules, policy, activity, coverage
) -> list[dict]:
    """Por cuota: riesgo, prioridad, motivo, evidencia GPS agregada y gestión sugerida."""
    effects = contributions(model, ordered[columns], labeled[columns])
    capacity = math.ceil(len(ordered) * rules.priority_fraction)
    prepaid = ordered.pagada_antes.fillna(0).to_numpy() > 0
    order = np.argsort(-np.where(prepaid, -1, probability), kind="stable")
    rank = np.empty(len(order), dtype=int)
    rank[order] = np.arange(1, len(order) + 1)
    lead = timedelta(days=policy["cuotas"]["anticipacion_dias"])
    daily = {c: g for c, g in activity.groupby("id_contrato")}
    queried = {
        c: g.fecha.to_numpy(dtype="datetime64[ns]") for c, g in coverage.groupby("id_contrato")
    }
    model_uses_gps = any(name in columns for name in GPS_FEATURES)
    records = []
    for position, (key, row) in enumerate(ordered.iterrows()):
        explained = factors(row[columns], effects.iloc[position], limit=4)
        rising = [f["group"] for f in explained if f["direction"] == "aumenta"]
        prioritized = bool(rank[position] <= capacity and not prepaid[position])
        # Las variables de pago se miden al día siguiente al corte: se resta ese día de más.
        overdue = max(0, int(row.dias_atraso_actual) - 1)
        context = context_signals(daily.get(key[0]), queried.get(key[0]), rules)
        seen = context["cobertura_28d"]
        state = "no consultada" if pd.isna(seen) else "observada" if seen > 0 else "sin reportes"
        # Un puntaje que use GPS posterior al corte solo existe cuando ese GPS ya ocurrió.
        available = row.limite_gps if model_uses_gps else CUTOFF
        action = recommend(
            prioritized=prioritized,
            days_overdue=overdue,
            drivers=rising,
            gps_state=state,
            rules=rules,
            policy=policy,
        )
        if prepaid[position]:
            action = {
                "code": "seguimiento",
                **policy["acciones"]["seguimiento"],
                "requires_human_review": True,
            }
        due = row.vencimiento
        signals = {
            k: None if pd.isna(context.get(k, np.nan)) else round(float(context[k]), 3)
            for k in GPS_FEATURES
        }
        records.append(
            {
                "id_contrato": key[0],
                "cuota": int(key[1]),
                "vencimiento": str(due.date()),
                "contactar_el": str(max(due - lead, available).date()),
                "disponible_desde": str(available.date()),
                "probability": round(float(probability[position]), 6),
                "rank": int(rank[position]),
                "prioritized": prioritized,
                "pagada_antes": bool(prepaid[position]),
                "dias_atraso_actual": overdue,
                "factors": explained,
                "gps": {
                    "estado": state,
                    "gps_dias_posteriores": 0,
                    "datos_hasta": str((CUTOFF - timedelta(days=1)).date()),
                    "senales": signals,
                },
                "action": action,
            }
        )
    return records


def run(
    data: Path,
    output: Path,
    candidates=FAST,
    log: Callable[[str], None] = print,
    force_payments_only: bool = False,
    daily: bool = False,
) -> dict:
    policy = load_policy()
    rules = business_rules(policy)
    mapping = policy["tablas_oficiales"]["plantilla_cuota"]
    template_path = data / "plantilla_predicciones_cuota.csv"
    raw, template = read_template(template_path, mapping)
    installments, _ = load_installments(data / "millennium-cuotas-y-pagos-1nov.xlsx")
    contracts = sorted(installments.id_contrato.unique())
    activity, coverage, with_week = merged_telemetry(data, contracts)
    clients = template.id_contrato.nunique()
    # Unidades sin datos de la semana nueva quedan como «no consultada» (faltante, no 0 km).
    gps_ready = with_week >= 0.95 * clients and not force_payments_only
    log(f"Plantilla: {len(template)} cuotas, {clients} clientes. GPS nuevo: {with_week}/{clients}")

    plan = ins.default_plan(CUTOFF.date(), rules)
    cutoffs = plan.training_cutoffs
    if daily:  # más filas de entrenamiento: todos los días hasta el último con etiquetas maduras
        span = pd.date_range(cutoffs[0], cutoffs[-1] + timedelta(days=6))
        cutoffs = [
            c for c in span if c + timedelta(days=1) <= CUTOFF - timedelta(days=rules.delay_days)
        ]
    rows = ins.build_rows(installments, cutoffs, activity, coverage, rules, CUTOFF)
    labeled = rows[rows.target.notna()]
    log(f"Filas {len(rows)}; etiquetadas {len(labeled)}; atrasadas {int(labeled.target.sum())}")
    result = ins.evaluate(rows, rules, plan.development, plan.holdout, list(candidates), log)

    preds = result["predictions"]

    def every(name, feature_set):
        return pd.concat(
            [preds[name, feature_set, "development"], preds[name, feature_set, "test"]]
        )

    def development(name, feature_set):
        return preds[name, feature_set, "development"]

    # El GPS solo entra si su mejora es concluyente: intervalo bootstrap (95%) por encima de 0
    # para el mejor candidato con GPS, medido SOLO en cortes de desarrollo (la prueba no decide).
    best_gps = max(
        (r for r in result["table"] if r["feature_set"] == "pagos_gps"),
        key=lambda r: selection_key(r["development"]),
    )
    gps_gain = ins.bootstrap_gain(
        development(best_gps["model"], "pagos"), development(best_gps["model"], "pagos_gps"), rules
    )
    use_gps = bool(gps_ready and gps_gain["low"] > 0)
    log(
        f"Mejora del GPS (IC 95%): {gps_gain['low']:+.3f} a {gps_gain['high']:+.3f}; "
        f"usar GPS: {use_gps}"
    )
    allowed = [r for r in result["table"] if use_gps or r["feature_set"] == "pagos"]
    best = max(allowed, key=lambda r: selection_key(r["development"]))
    chosen = next(c for c in candidates if c.name == best["model"])
    columns = ins.FEATURE_SETS[best["feature_set"]]
    base_rate = float(labeled.target.mean())
    pair = {
        s: next(r for r in result["table"] if r["model"] == chosen.name and r["feature_set"] == s)
        for s in ins.FEATURE_SETS
    }
    interval = ins.bootstrap_gain(
        every(chosen.name, "pagos"), every(chosen.name, "pagos_gps"), rules
    )

    model = chosen.build().fit(labeled[columns], labeled.target.astype(int))
    score_rows = ins.build_rows(installments, [CUTOFF], activity, coverage, rules, CUTOFF, template)
    lookup = score_rows.reset_index().set_index(["id_contrato", "cuota"])
    ordered = lookup.loc[list(zip(template.id_contrato, template.cuota, strict=True))]
    if not (ordered.vencimiento.to_numpy() == template.vencimiento.to_numpy()).all():
        raise ValueError("Las fechas de vencimiento de la plantilla no coinciden con el Excel.")
    probability = model.predict_proba(ordered[columns])[:, 1]

    output.mkdir(parents=True, exist_ok=True)
    records = scoring_records(
        model, ordered, columns, labeled, probability, rules, policy, activity, coverage
    )
    (output / "cuotas_scoring.json").write_text(
        json.dumps(
            {
                "corte": str(CUTOFF.date()),
                "fuente": "real",
                "etiquetas": "derivadas",
                "gps_semana_nueva": bool(use_gps),
                "cuotas": records,
            },
            ensure_ascii=False,
            allow_nan=False,
        ),
        encoding="utf-8",
    )
    text = raw.copy()
    text[mapping["probabilidad"]] = [f"{p:.6f}" for p in probability]
    target = output / "predicciones_cuota.csv"
    write_submission(template_path, target, text.to_csv(index=False, lineterminator="\n"))
    problems = validate_csv(template_path, target, mapping)
    if problems:
        raise ValueError("; ".join(problems))
    summary = {
        "corte": str(CUTOFF.date()),
        "etiquetas": "derivadas del Excel (no oficiales)",
        "nota": "Los cortes de prueba ya fueron examinados: no son una evaluación independiente.",
        "entrenamiento": {
            "filas": int(len(labeled)),
            "atrasadas": int(labeled.target.sum()),
            "tasa_base": round(base_rate, 4),
            "cortes": [str(c.date()) for c in plan.training_cutoffs],
            "cortes_diarios": daily,
        },
        "desarrollo": [str(c.date()) for c in plan.development],
        "prueba": [str(c.date()) for c in plan.holdout],
        "gps_nuevo_clientes": int(with_week),
        "gps_nuevo_clientes_sin_datos": int(clients - with_week),
        "seleccionado": {"modelo": chosen.name, "variables": best["feature_set"]},
        "tabla": result["table"],
        "regla_tradicional": result["rule"],
        "gps_mismo_modelo": {s: {p: pair[s][p] for p in ("development", "test")} for s in pair},
        "gps_mejora_intervalo_95_todos_los_cortes": interval,
        "gps_mejor_candidato_intervalo_95_desarrollo": gps_gain,
        "usa_gps": use_gps,
        "lift_prueba": ins.lift(pair[best["feature_set"]]["test"], base_rate),
        "prediccion": {
            "cuotas": len(probability),
            "media": float(probability.mean()),
            "min": float(probability.min()),
            "max": float(probability.max()),
        },
    }
    (output / "cuotas_metrics.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1, default=float), encoding="utf-8"
    )
    return summary


DEMO_CANDIDATES = [c for c in FAST if c.name in ("logistica_c0.1", "bosque_d4", "catboost_d3")]


def demo(installments, activity, coverage, output: Path, log=print) -> dict:
    """Misma lógica con datos sintéticos: cuotas de las 2 semanas siguientes al corte."""
    policy = load_policy()
    rules = business_rules(policy)
    plan = ins.default_plan(CUTOFF.date(), rules)
    rows = ins.build_rows(installments, plan.training_cutoffs, activity, coverage, rules, CUTOFF)
    labeled = rows[rows.target.notna()]
    result = ins.evaluate(rows, rules, plan.development, plan.holdout, DEMO_CANDIDATES, log)
    # La demo replica el modelo operativo (solo pagos): así evidencia y fechas son coherentes.
    payments = [r for r in result["table"] if r["feature_set"] == "pagos"]
    best = max(payments, key=lambda r: selection_key(r["development"]))
    chosen = next(c for c in DEMO_CANDIDATES if c.name == best["model"])
    columns = ins.FEATURE_SETS[best["feature_set"]]
    eligible = ins.eligible_contracts(installments, CUTOFF, rules)
    window = installments[
        installments.id_contrato.isin(eligible)
        & (installments.vencimiento > CUTOFF)
        & (installments.vencimiento <= CUTOFF + timedelta(days=ins.HORIZON_DAYS))
        & ~installments.refinanciada
    ]
    template = window[["id_contrato", "cuota", "vencimiento"]].reset_index(drop=True)
    scored = ins.build_rows(installments, [CUTOFF], activity, coverage, rules, CUTOFF, template)
    ordered = (
        scored.reset_index()
        .set_index(["id_contrato", "cuota"])
        .loc[list(zip(template.id_contrato, template.cuota, strict=True))]
    )
    model = chosen.build().fit(labeled[columns], labeled.target.astype(int))
    probability = model.predict_proba(ordered[columns])[:, 1]
    records = scoring_records(
        model, ordered, columns, labeled, probability, rules, policy, activity, coverage
    )
    output.mkdir(parents=True, exist_ok=True)
    (output / "cuotas_scoring.json").write_text(
        json.dumps(
            {
                "corte": str(CUTOFF.date()),
                "fuente": "simulado",
                "etiquetas": "sintéticas",
                "gps_semana_nueva": False,
                "cuotas": records,
            },
            ensure_ascii=False,
            allow_nan=False,
        ),
        encoding="utf-8",
    )
    return {
        "seleccionado": {"modelo": chosen.name, "variables": best["feature_set"]},
        "cuotas": len(records),
    }
