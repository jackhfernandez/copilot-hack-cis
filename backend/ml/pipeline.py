"""Orquesta datos → variables → validación → modelo → alertas, CSV y evidencias."""

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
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
from ml.features import (
    GPS_BASE,
    GPS_NEW,
    PAYMENT_BASE,
    PAYMENT_NEW,
    build_features,
    quality_report,
)
from ml.gps import load_cache
from ml.models import CANDIDATES, Calibrated, candidate
from ml.policy import business_rules, load_policy
from ml.predict import EXPLANATIONS, evaluation_csv
from ml.preprocessing import SNAPSHOT_KEY, BusinessRules, build_target
from ml.scoring import build_records
from ml.submission import TEMPLATE_NAME, read_template, submission_text, write_submission
from ml.train import (
    FEATURE_SETS,
    compare_models,
    fit,
    folds,
    merit,
    out_of_time,
    score_metrics,
)
from ml.validation import early_delay_finding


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
        if row["group"] == "gps"
        # La interacción con el atraso no es una señal de uso del vehículo por sí sola.
        and row["feature"] != "atraso_x_caida_km"
        and row.get("standardized_difference") is not None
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


@dataclass
class Dataset:
    installments: pd.DataFrame
    activity: pd.DataFrame
    queried: pd.DataFrame
    features: pd.DataFrame
    target: pd.Series
    weekly: pd.DatetimeIndex
    states: pd.DataFrame
    label_source: str
    rules: BusinessRules
    contracts: list[str]


def prepare_dataset(
    installments: pd.DataFrame,
    cache: Path,
    *,
    cutoff: date,
    official: Path | None = None,
    allow_derived: bool = False,
    policy: dict | None = None,
    telemetry: tuple[pd.DataFrame, pd.DataFrame] | None = None,
    log: Callable[[str], None] = print,
) -> Dataset:
    """Cortes históricos, variables y etiquetas usando solo información previa al corte."""
    policy = policy or load_policy()
    rules = business_rules(policy)
    start = date.fromisoformat(policy["entrenamiento"]["inicio_gps"])
    # Nada posterior al corte entra al proceso: los pagos desde ese día se desconocen.
    installments = installments.copy()
    for column in ("completada", "primer_pago"):
        if column in installments:
            installments.loc[installments[column] >= pd.Timestamp(cutoff), column] = pd.NaT

    log("Integrando telemetría en actividad diaria")
    contracts = sorted(installments.id_contrato.unique())
    # `telemetry` permite recibir agregados ya calculados (ml.batch) sin caché de puntos.
    activity, queried = telemetry or load_cache(cache, contracts, policy["gps"])
    activity = activity[activity.fecha < pd.Timestamp(cutoff)]
    queried = queried[queried.fecha < pd.Timestamp(cutoff)]

    horizon = timedelta(days=rules.horizon_days)
    historical = [
        day
        for day in weekly_cutoffs(start + timedelta(days=6), cutoff)
        if day + horizon <= cutoff
    ]
    # Cortes diarios intermedios: solo amplían el ajuste, nunca la evaluación.
    daily = [
        day
        for day in weekly_cutoffs(start + timedelta(days=4), cutoff, step=1)
        if day + horizon <= cutoff
    ]
    states, label_source = _label_states(
        installments, daily, cutoff, rules.horizon_days, official, policy, allow_derived
    )
    if label_source == "oficial":
        dates = pd.to_datetime(states.fecha_estado).dt.normalize()
        states = states.assign(fecha_estado=dates)
        observed_until = dates.max().date()
        historical = sorted(
            day.date()
            for day in dates.unique()
            if day.date() >= start + timedelta(days=6)
            and day.date() + horizon <= min(cutoff, observed_until)
        )
        daily = historical
    if not historical:
        raise MissingLabels("No hay cortes históricos con horizonte completo para entrenar.")

    bounds = installments.groupby("id_contrato").vencimiento.agg(["min", "max"])
    snapshots = []
    for day in sorted(set(daily) | set(historical)):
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

    log(f"Construyendo variables para {len(snapshots)} cortes (semanales y diarios)")
    features = build_features(snapshots, installments, activity, queried, rules)
    stamped = states.assign(fecha_estado=pd.to_datetime(states.fecha_estado, utc=True))
    target = build_target(snapshots, stamped, rules)
    target.index = features.index
    weekly = pd.DatetimeIndex([pd.Timestamp(day) for day in historical])
    return Dataset(
        installments,
        activity,
        queried,
        features,
        target,
        weekly,
        states,
        label_source,
        rules,
        contracts,
    )


def optimized_candidates(output: Path) -> list:
    """Candidatos hallados por `ml.optimize` (si existen en la carpeta de resultados)."""
    path = output / "optimizacion.json"
    if not path.is_file():
        return []
    studies = json.loads(path.read_text(encoding="utf-8")).get("studies", {})
    return [
        candidate(f"optuna_{key}", item["family"], item["params"], item["daily"])
        for key, item in sorted(studies.items())
    ]


ABLATIONS = {
    "sin variables nuevas de pagos": PAYMENT_NEW,
    "sin historial base de pagos": PAYMENT_BASE,
    "sin GPS base": GPS_BASE,
    "sin GPS nuevas": GPS_NEW,
    "sin señal y cobertura": [
        "cobertura_7d",
        "cobertura_28d",
        "dias_sin_reporte",
        "cambio_cobertura",
        "huecos_28d",
    ],
}


def _ablation(candidate_, data: Dataset, training: pd.Series, comparison: dict) -> list[dict]:
    splits = folds(training.index, training, data.rules, data.weekly)
    starts = comparison["test_cutoffs"][0]
    periods = {
        "development": [s for s in splits if str(s[1][0][1].date()) < starts],
        "test": [s for s in splits if str(s[1][0][1].date()) >= starts],
    }
    rows = []
    for name, removed in {"todas las variables": [], **ABLATIONS}.items():
        columns = [c for c in FEATURE_SETS["pagos_gps"] if c not in removed]
        row = {"group": name, "features": len(columns)}
        for period, chosen in periods.items():
            scored = out_of_time(
                candidate_, data.features, training, chosen, columns, data.weekly
            )
            row[period] = score_metrics(scored, data.rules)
        rows.append(row)
    return rows


def _trend(data: Dataset, cutoff: date, current: pd.DataFrame, expected: float) -> list[dict]:
    """Evolución semanal de la cartera con hechos observables en cada corte."""
    rules = data.rules
    rows = []
    for moment in data.weekly.append(pd.DatetimeIndex([pd.Timestamp(cutoff)])).unique():
        is_now = moment == pd.Timestamp(cutoff)
        if is_now:
            late = current.dias_atraso_actual
            labels = pd.Series(dtype=float)
        else:
            frame = data.features.xs(moment, level="fecha_corte", drop_level=False)
            late = frame.dias_atraso_actual
            labels = data.target.reindex(frame.index).dropna()
        rows.append(
            {
                "cutoff": moment.date().isoformat(),
                "contracts": int(len(late)),
                "current": int((late == 0).sum()),
                "early_overdue": int(((late > 0) & (late < rules.delay_days)).sum()),
                "in_default": int((late >= rules.delay_days).sum()),
                "new_default_rate": None if labels.empty else float(labels.astype(int).mean()),
                "expected_new_defaults": round(expected, 1) if is_now else None,
                "observed_new_defaults": None if labels.empty else int(labels.sum()),
            }
        )
    return rows


def _persistence(data: Dataset) -> float | None:
    """Fracción histórica de contratos ya morosos que seguían en 7+ días dentro del horizonte."""
    states = data.states.assign(fecha_estado=pd.to_datetime(data.states.fecha_estado))
    table = states.pivot_table(index="id_contrato", columns="fecha_estado", values="dias_atraso")
    hits = total = 0
    for moment in data.weekly:
        steps = range(7, data.rules.horizon_days + 1, 7)
        later = [moment + pd.Timedelta(days=step) for step in steps]
        if moment not in table or any(day not in table for day in later):
            continue
        late = table[moment] >= data.rules.delay_days
        still = (table.loc[late, later] >= data.rules.delay_days).any(axis=1)
        hits += int(still.sum())
        total += int(late.sum())
    return hits / total if total else None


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
    data = prepare_dataset(
        installments,
        cache,
        cutoff=cutoff,
        official=official,
        allow_derived=allow_derived,
        policy=policy,
        telemetry=telemetry,
        log=log,
    )
    rules, contracts = data.rules, data.contracts
    installments, activity, queried = data.installments, data.activity, data.queried
    features, target, label_source = data.features, data.target, data.label_source
    if target.dropna().nunique() != 2:
        raise MissingLabels("Las etiquetas no contienen ambos resultados; no se puede entrenar.")

    evaluation_path = find_official_table(official, "evaluacion")
    template = None
    if official is not None and (official / TEMPLATE_NAME).is_file():
        template = official / TEMPLATE_NAME
    template_map = policy["tablas_oficiales"]["plantilla"]
    raw = None
    if evaluation_path is not None:
        evaluation = read_official_table(evaluation_path, policy["tablas_oficiales"]["evaluacion"])
        evaluation_source = "oficial"
    elif template is not None:
        raw, evaluation = read_template(template, template_map)
        evaluation_source = "plantilla"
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
        data.weekly = data.weekly[data.weekly < limit]
        if target.dropna().nunique() != 2:
            raise MissingLabels(
                "No hay etiquetas anteriores a los cortes de evaluación (con su horizonte)."
            )
    weekly_target = target[target.index.get_level_values("fecha_corte").isin(data.weekly)]
    positives = int(weekly_target.sum())
    log(
        f"Filas semanales etiquetadas: {int(weekly_target.notna().sum())}; positivos: {positives}"
    )
    weekly_features = features.loc[weekly_target.index]
    quality = quality_report(weekly_features, weekly_target)
    output.mkdir(parents=True, exist_ok=True)
    if candidates is None:
        candidates = CANDIDATES + optimized_candidates(output)
    in_default = {
        moment: int(
            (features.xs(moment, level="fecha_corte").dias_atraso_actual >= rules.delay_days).sum()
        )
        for moment in data.weekly
    }
    comparison = compare_models(
        features,
        target,
        rules,
        policy["entrenamiento"]["semanas_prueba"],
        candidates=candidates,
        log=log,
        weekly=data.weekly,
        excluded=in_default,
    )
    final = comparison.pop("final_candidate")
    every = {item.name: item for item in comparison.pop("candidates")}
    labeled = comparison.pop("labeled")
    training = comparison.pop("training_target")
    columns = FEATURE_SETS[comparison["selected"]["feature_set"]]
    log(f"Modelo seleccionado: {final.name} [{comparison['selected']['feature_set']}]")
    model = fit(final, features, training, columns, data.weekly)
    if comparison["calibration"]["applied"]:
        model = Calibrated(
            model, comparison["calibration"]["slope"], comparison["calibration"]["intercept"]
        )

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

    # Contratos ya en mora: no pueden ser un atraso NUEVO (regla configurable).
    persistence = _persistence(data)
    mode = policy.get("entrega", {}).get("mora_vigente", "sin_nuevo_atraso")
    late_now = scoring_features.dias_atraso_actual >= rules.delay_days
    as_new = probabilities.where(~late_now, 0.0)
    as_state = probabilities.where(~late_now, persistence if persistence is not None else 1.0)
    submitted, variant = (as_state, as_new) if mode == "estado" else (as_new, as_state)
    if evaluation_source == "plantilla":
        order = pd.MultiIndex.from_frame(keys[SNAPSHOT_KEY])
        column = template_map["probabilidad"]
        text = submission_text(raw, submitted.reindex(order).to_numpy(), column)
        write_submission(template, output / "entrega" / "predicciones_millennium.csv", text)
        other = submission_text(raw, variant.reindex(order).to_numpy(), column)
        write_submission(template, output / "reportes" / "variante_mora.csv", other)
    else:
        utc = submitted.copy()
        utc.index = pd.MultiIndex.from_arrays(
            [
                submitted.index.get_level_values(0),
                submitted.index.get_level_values(1).tz_localize("UTC"),
            ],
            names=SNAPSHOT_KEY,
        )
        text = evaluation_csv(evaluation, utc, policy["tablas_oficiales"]["columna_probabilidad"])
    (output / "predicciones.csv").write_text(text, encoding="utf-8", newline="")

    log("Ablación de variables e incertidumbre entre modelos")
    gps_best = every[comparison["gps_comparison"]["model"]]
    ablation = _ablation(gps_best, data, training, comparison)
    final_set = comparison["selected"]["feature_set"]
    close = sorted(
        (row for row in comparison["table"] if row["feature_set"] == final_set),
        key=lambda row: -merit(row["development"]),
    )[:5]
    now = scoring_features.xs(pd.Timestamp(cutoff), level="fecha_corte", drop_level=False)
    fitted = [
        (row["model"], fit(every[row["model"]], features, training, columns, data.weekly))
        for row in close
    ]
    alternatives = pd.DataFrame(
        {name: item.predict_proba(now[columns])[:, 1] for name, item in fitted},
        index=now.index,
    )
    alternatives["operativo"] = probabilities.loc[now.index]

    log("Generando explicaciones y gestiones sugeridas")
    background = features.loc[labeled.index]
    records, driver_counts, effects = build_records(
        model,
        columns,
        now,
        background,
        installments,
        activity,
        queried,
        cutoff,
        rules,
        policy,
        alternatives,
    )

    metadata = {
        "source": source,
        "cutoff": cutoff.isoformat(),
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "label_source": label_source,
        "evaluation_source": evaluation_source,
        "rules": asdict(rules),
    }
    expected = sum(item["probability"] for item in records if item["days_overdue"] < 7)
    early = early_delay_finding(features, labeled, rules)
    importance = effects.abs().mean().sort_values(ascending=False)
    evaluated = keys[keys.fecha_corte == pd.Timestamp(cutoff)]
    submitted_now = submitted.reindex(pd.MultiIndex.from_frame(evaluated[SNAPSHOT_KEY]))
    metrics = {
        **metadata,
        **comparison,
        "data": {
            "contracts": len(contracts),
            "installments": int(len(installments)),
            "labeled_rows": int(labeled.size),
            "positives": int(labeled.sum()),
            "training_rows": int(training.size),
            "contracts_with_gps": int(activity.id_contrato.nunique()),
            "gps_vehicle_days": int(len(activity)),
            "gps_queried_days": int(len(queried)),
        },
        "quality": quality,
        "findings": _findings(quality, weekly_target, weekly_features, rules),
        "early_delay": early,
        "ablation": ablation,
        "importance": [
            {
                "feature": name,
                "label": EXPLANATIONS[name][1],
                "group": EXPLANATIONS[name][0],
                "weight": round(float(value), 5),
            }
            for name, value in importance.head(15).items()
        ],
        "trend": _trend(data, cutoff, now, expected),
        "submission": {
            "rows": int(len(evaluation)),
            "rows_in_default": int(late_now.reindex(submitted_now.index).sum()),
            "default_mode": mode,
            "historical_persistence": persistence,
        },
        "top_drivers": [
            {"label": label, "count": count} for label, count in driver_counts.most_common(6)
        ],
    }
    scoring = {**metadata, "contracts": records}
    flagged = [item["probability"] for item in records if item["prioritized"]]
    # Paquete autosuficiente para puntuar datos nuevos sin reentrenar.
    joblib.dump(
        {
            "model": model,
            "name": final.name,
            "columns": columns,
            "metadata": metadata,
            "rules": rules,
            "background": background[columns]
            .sample(min(500, len(background)), random_state=42)
            .reset_index(drop=True),
            "alternatives": fitted,
            "priority_threshold": min(flagged) if flagged else 1.0,
        },
        output / "modelo.joblib",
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
    ranking = [item for item in records if item["prioritized"]]
    (output / "reportes").mkdir(exist_ok=True)
    pd.DataFrame(
        [
            {
                "posicion": position,
                "id_contrato": item["id_contrato"],
                "probabilidad": item["probability"],
                "rango_bajo": item["uncertainty"]["low"],
                "rango_alto": item["uncertainty"]["high"],
                "dias_atraso": item["days_overdue"],
                "calidad_datos": item["data_quality"]["level"],
                "motivo": " ".join(
                    f["detail"] for f in item["factors"] if f["direction"] == "aumenta"
                ),
                "accion": item["action"]["titulo"],
                "plazo": item["action"]["plazo"],
                "requiere_revision_humana": "si",
            }
            for position, item in enumerate(ranking, 1)
        ]
    ).to_csv(output / "reportes" / "ranking_top20.csv", index=False, encoding="utf-8-sig")
    return metrics


def _write_json(path: Path, payload: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, allow_nan=False, default=str), encoding="utf-8"
    )
    temporary.replace(path)
