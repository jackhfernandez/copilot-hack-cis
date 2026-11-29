"""Orquesta datos → variables → validación → modelo → alertas, CSV y evidencias."""

import json
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import joblib
import pandas as pd

from ml.data import (
    derive_weekly_states,
    find_official_table,
    read_official_table,
    weekly_cutoffs,
)
from ml.evaluate import priority_size
from ml.features import GPS_FEATURES, build_features, quality_report
from ml.gps import load_cache
from ml.policy import business_rules, load_policy, recommend
from ml.predict import EXPLANATIONS, contributions, evaluation_csv, factors
from ml.preprocessing import SNAPSHOT_KEY, build_target
from ml.train import FEATURE_SETS, compare_models, fit

SERIES_DAYS = 56


class MissingLabels(Exception):
    pass


def _label_states(
    installments: pd.DataFrame,
    cutoffs: list[date],
    observed_until: date,
    horizon: int,
    official: Path | None,
    policy: dict,
    allow_derived: bool,
) -> tuple[pd.DataFrame, str]:
    path = find_official_table(official, "estados_semanales")
    if path is not None:
        mapping = policy["tablas_oficiales"]["estados_semanales"]
        return read_official_table(path, mapping), "oficial"
    if not allow_derived:
        raise MissingLabels(
            "BLOQUEO: no se encontró la tabla oficial estados_semanales. Colócala en la carpeta "
            "privada o ejecuta con --etiquetas derivadas para reconstruir una etiqueta "
            "provisional desde la planilla de cuotas (quedará marcada como no oficial)."
        )
    days = {
        cutoff + timedelta(days=step) for cutoff in cutoffs for step in range(0, horizon + 1, 7)
    }
    return (
        derive_weekly_states(installments, sorted(day for day in days if day <= observed_until)),
        "derivada",
    )


def _findings(quality: list[dict], target: pd.Series, features: pd.DataFrame, rules) -> list[dict]:
    """Hallazgos calculados sobre filas etiquetadas; asociaciones, no causalidad."""
    labeled = target.dropna().astype(int)
    findings = []
    base = float(labeled.mean())
    late = features.loc[labeled.index].dias_atraso_actual.gt(0)
    if labeled.sum() and late.any() and (~late).any():
        findings.append(
            {
                "title": "Un atraso pequeño ya vigente es la señal de alarma más directa",
                "detail": (
                    f"Con atraso de 1 a {rules.delay_days - 1} días al corte, "
                    f"{labeled[late].mean():.1%} pasó a {rules.delay_days}+ días; sin atraso "
                    f"vigente, {labeled[~late].mean():.1%}. Base general: {base:.1%}."
                ),
            }
        )
    gps = [
        row
        for row in quality
        if row["group"] == "gps" and row.get("standardized_difference") is not None
    ]
    if gps:
        top = max(gps, key=lambda row: abs(row["standardized_difference"]))
        strength = abs(top["standardized_difference"])
        reading = "débil" if strength < 0.2 else "moderada" if strength < 0.5 else "clara"
        findings.append(
            {
                "title": "Hipótesis del uso del vehículo antes del atraso",
                "detail": (
                    "La señal GPS que más separa a quienes luego se atrasan es "
                    f"'{EXPLANATIONS[top['feature']][1].lower()}' (media "
                    f"{top['mean_positive']:.2f} frente a {top['mean_negative']:.2f}; diferencia "
                    f"estandarizada {top['standardized_difference']}, asociación {reading}). "
                    "No demuestra causalidad."
                ),
            }
        )
    return findings


def _series(activity: pd.DataFrame, queried: pd.DataFrame, contract: str, cutoff: date) -> list:
    end = pd.Timestamp(cutoff)
    days = pd.date_range(end - pd.Timedelta(days=SERIES_DAYS), end - pd.Timedelta(days=1))
    observed = activity[activity.id_contrato == contract].set_index("fecha")
    asked = set(queried[queried.id_contrato == contract].fecha)
    rows = []
    for day in days:
        if day in observed.index:
            row = observed.loc[day]
            rows.append(
                {
                    "date": day.date().isoformat(),
                    "state": "reportado",
                    "km": round(float(row.km), 1),
                    "active_hours": int(row.horas_activas),
                }
            )
        else:
            rows.append(
                {
                    "date": day.date().isoformat(),
                    "state": "sin señal" if day in asked else "no consultado",
                    "km": None,
                    "active_hours": None,
                }
            )
    return rows


def run_pipeline(
    installments: pd.DataFrame,
    cache: Path,
    output: Path,
    *,
    cutoff: date,
    source: str,
    official: Path | None = None,
    allow_derived: bool = False,
    policy: dict | None = None,
    candidates: list | None = None,
    telemetry: tuple[pd.DataFrame, pd.DataFrame] | None = None,
    log: Callable[[str], None] = print,
) -> dict:
    policy = policy or load_policy()
    rules = business_rules(policy)
    training = policy["entrenamiento"]
    start = date.fromisoformat(training["inicio_gps"])
    # Nada posterior al corte entra al proceso: los pagos desde ese día se desconocen.
    installments = installments.copy()
    installments.loc[installments.completada >= pd.Timestamp(cutoff), "completada"] = pd.NaT

    log("Integrando telemetría en actividad diaria")
    contracts = sorted(installments.id_contrato.unique())
    # `telemetry` permite recibir agregados ya calculados (ml.batch) sin caché de puntos.
    activity, queried = telemetry or load_cache(cache, contracts, policy["gps"])
    activity = activity[activity.fecha < pd.Timestamp(cutoff)]
    queried = queried[queried.fecha < pd.Timestamp(cutoff)]

    historical = [
        day
        for day in weekly_cutoffs(start + timedelta(days=6), cutoff)
        if day + timedelta(days=rules.horizon_days) <= cutoff
    ]
    states, label_source = _label_states(
        installments,
        historical,
        cutoff,
        rules.horizon_days,
        official,
        policy,
        allow_derived,
    )
    if label_source == "oficial":
        dates = pd.to_datetime(states.fecha_estado).dt.normalize()
        states = states.assign(fecha_estado=dates)
        observed_until = dates.max().date()
        historical = sorted(
            day.date()
            for day in dates.unique()
            if day.date() >= start + timedelta(days=6)
            and day.date() + timedelta(days=rules.horizon_days) <= min(cutoff, observed_until)
        )
    if not historical:
        raise MissingLabels("No hay cortes históricos con horizonte completo para entrenar.")

    bounds = installments.groupby("id_contrato").vencimiento.agg(["min", "max"])
    snapshots = []
    for day in historical:
        moment = pd.Timestamp(day)
        started = bounds["min"] < moment
        # Contratos vigentes: con cuota próxima o aún abierta al corte.
        open_ids = installments[
            ~installments.refinanciada
            & (installments.vencimiento < moment)
            & ~(installments.completada < moment)
        ].id_contrato.unique()
        active = started & (
            (bounds["max"] >= moment - pd.Timedelta(days=7)) | bounds.index.isin(open_ids)
        )
        snapshots.extend((contract, day) for contract in bounds.index[active])
    snapshots = pd.DataFrame(snapshots, columns=SNAPSHOT_KEY)
    snapshots["fecha_corte"] = pd.to_datetime(snapshots.fecha_corte)

    log(f"Construyendo variables para {len(snapshots)} cortes históricos")
    features = build_features(snapshots, installments, activity, queried, rules)
    states = states.assign(fecha_estado=pd.to_datetime(states.fecha_estado, utc=True))
    target = build_target(snapshots, states, rules)
    target.index = features.index
    if target.dropna().nunique() != 2:
        raise MissingLabels("Las etiquetas no contienen ambos resultados; no se puede entrenar.")

    evaluation_path = find_official_table(official, "evaluacion")
    if evaluation_path is not None:
        evaluation = read_official_table(evaluation_path, policy["tablas_oficiales"]["evaluacion"])
        evaluation_source = "oficial"
    else:
        evaluation = pd.DataFrame({"id_contrato": contracts, "fecha_corte": cutoff.isoformat()})
        evaluation_source = "provisional"
    keys = evaluation.assign(fecha_corte=pd.to_datetime(evaluation.fecha_corte).dt.normalize())
    unknown = int((~keys.id_contrato.isin(contracts)).sum())
    if unknown:
        raise ValueError(f"{unknown} filas de evaluacion no existen en la planilla de cuotas.")
    if evaluation_source == "oficial":
        # Ninguna etiqueta de ajuste puede alcanzar el primer corte que se evalúa.
        limit = keys.fecha_corte.min() - pd.Timedelta(days=rules.horizon_days)
        target = target.where(target.index.get_level_values("fecha_corte") < limit)
        if target.dropna().nunique() != 2:
            raise MissingLabels(
                "No hay etiquetas anteriores a los cortes de evaluación (con su horizonte)."
            )
    positives = int(target.sum())
    log(f"Filas etiquetadas utilizables: {int(target.notna().sum())}; positivos: {positives}")
    quality = quality_report(features, target)
    arguments = {} if candidates is None else {"candidates": candidates}
    comparison = compare_models(
        features, target, rules, training["semanas_prueba"], log=log, **arguments
    )
    candidate = comparison.pop("final_candidate")
    labeled = comparison.pop("labeled")
    columns = FEATURE_SETS[comparison["selected"]["feature_set"]]
    log(f"Modelo seleccionado: {candidate.name} [{comparison['selected']['feature_set']}]")
    model = fit(candidate, features, labeled, columns)

    current = pd.DataFrame({"id_contrato": contracts, "fecha_corte": pd.Timestamp(cutoff)})
    scoring_rows = pd.concat([keys[SNAPSHOT_KEY], current]).drop_duplicates(ignore_index=True)
    if (scoring_rows.fecha_corte > pd.Timestamp(cutoff)).any():
        raise ValueError(
            "evaluacion tiene cortes posteriores al corte configurado; ajusta el corte."
        )
    scoring_features = build_features(scoring_rows, installments, activity, queried, rules)
    probabilities = pd.Series(
        model.predict_proba(scoring_features[columns])[:, 1], index=scoring_features.index
    )
    output.mkdir(parents=True, exist_ok=True)
    utc_predictions = probabilities.copy()
    utc_predictions.index = pd.MultiIndex.from_arrays(
        [
            probabilities.index.get_level_values(0),
            probabilities.index.get_level_values(1).tz_localize("UTC"),
        ],
        names=SNAPSHOT_KEY,
    )
    (output / "predicciones.csv").write_text(
        evaluation_csv(
            evaluation,
            utc_predictions,
            policy["tablas_oficiales"]["columna_probabilidad"],
        ),
        encoding="utf-8",
        newline="",
    )

    log("Generando explicaciones y gestiones sugeridas")
    now = scoring_features.xs(pd.Timestamp(cutoff), level="fecha_corte", drop_level=False)
    effects = contributions(model, now[columns], features.loc[labeled.index, columns])
    overdue_now = now.dias_atraso_actual.droplevel("fecha_corte")
    # Primero lo prevenible (por probabilidad) y después la mora vigente (por antigüedad).
    eligible = sorted(
        (item for item in contracts if overdue_now[item] < rules.delay_days),
        key=lambda item: (-probabilities[item, pd.Timestamp(cutoff)], item),
    )
    ordered = eligible + sorted(
        (item for item in contracts if overdue_now[item] >= rules.delay_days),
        key=lambda item: (-overdue_now[item], item),
    )
    # La capacidad de gestión preventiva es la fracción sobre los contratos aún prevenibles.
    priority = set(eligible[: priority_size(len(eligible), rules.priority_fraction)])
    history = {contract: group for contract, group in installments.groupby("id_contrato")}
    records, driver_counts = [], Counter()
    for contract in ordered:
        key = (contract, pd.Timestamp(cutoff))
        row = now.loc[key]
        explained = factors(row, effects.loc[key])
        rising = [item["group"] for item in explained if item["direction"] == "aumenta"]
        overdue = int(row.dias_atraso_actual)
        series = _series(activity, queried, contract, cutoff)
        recent = series[-rules.lookback_days :]
        asked = sum(day["state"] != "no consultado" for day in recent)
        reported = sum(day["state"] == "reportado" for day in recent)
        gps_state = "no consultada" if not asked else "observada" if reported else "sin reportes"
        action = recommend(
            prioritized=contract in priority,
            days_overdue=overdue,
            drivers=rising,
            gps_state=gps_state,
            rules=rules,
            policy=policy,
        )
        if contract in priority and rising:
            driver_counts[next(f["label"] for f in explained if f["direction"] == "aumenta")] += 1
        group = history[contract]
        past = group[~group.refinanciada & (group.vencimiento < pd.Timestamp(cutoff))]
        upcoming = group[
            ~group.refinanciada
            & (group.vencimiento >= pd.Timestamp(cutoff))
            & group.completada.isna()
        ].vencimiento
        paid = past[past.completada.notna()]
        records.append(
            {
                "id_contrato": contract,
                "probability": round(float(probabilities[key]), 6),
                "prioritized": contract in priority,
                "days_overdue": overdue,
                "overdue_installments": int(row.cuotas_abiertas),
                "next_due_date": None if upcoming.empty else upcoming.min().date().isoformat(),
                "payments": [
                    {
                        "due_date": item.vencimiento.date().isoformat(),
                        "days_late": max(0, int((item.completada - item.vencimiento).days)),
                    }
                    for item in paid.tail(20).itertuples()
                ],
                "factors": explained,
                "action": action,
                "gps": {
                    "status": gps_state,
                    "observed_days": reported if asked else None,
                    "queried_days": asked,
                    "window_days": rules.lookback_days,
                },
                "series": series,
                "features": {
                    name: None if pd.isna(row[name]) else round(float(row[name]), 4)
                    for name in GPS_FEATURES
                },
            }
        )

    metadata = {
        "source": source,
        "cutoff": cutoff.isoformat(),
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "label_source": label_source,
        "evaluation_source": evaluation_source,
        "rules": asdict(rules),
    }
    metrics = {
        **metadata,
        **comparison,
        "data": {
            "contracts": len(contracts),
            "installments": int(len(installments)),
            "labeled_rows": int(labeled.size),
            "positives": int(labeled.sum()),
            "contracts_with_gps": int(activity.id_contrato.nunique()),
            "gps_vehicle_days": int(len(activity)),
            "gps_queried_days": int(len(queried)),
        },
        "quality": quality,
        "findings": _findings(quality, target, features, rules),
        "top_drivers": [
            {"label": label, "count": count} for label, count in driver_counts.most_common(6)
        ],
    }
    scoring = {**metadata, "contracts": records}
    joblib.dump(
        {"model": model, "columns": columns, "metadata": metadata}, output / "modelo.joblib"
    )
    _write_json(output / "scoring.json", scoring)
    _write_json(output / "metrics.json", metrics)
    pd.DataFrame(
        [
            {
                "id_contrato": item["id_contrato"],
                "fecha_corte": cutoff.isoformat(),
                "prob_atraso": item["probability"],
                "motivo": " ".join(
                    f["detail"] for f in item["factors"] if f["direction"] == "aumenta"
                )
                or "Sin factores que eleven el riesgo.",
                "accion": item["action"]["titulo"],
                "canal": item["action"]["canal"],
                "plazo": item["action"]["plazo"],
                "requiere_revision_humana": "si",
            }
            for item in records
            if item["prioritized"] or item["days_overdue"] >= rules.delay_days
        ]
    ).to_csv(output / "alertas.csv", index=False, encoding="utf-8-sig")
    _write_json(output / "quality.json", {"features": quality})
    return metrics


def _write_json(path: Path, payload: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, allow_nan=False, default=str), encoding="utf-8"
    )
    temporary.replace(path)
