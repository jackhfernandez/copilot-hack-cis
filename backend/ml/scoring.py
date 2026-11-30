"""Fichas por contrato: mismo código para el entrenamiento y para las nuevas predicciones."""

from collections import Counter
from datetime import date

import pandas as pd

from ml.evaluate import priority_size
from ml.features import GPS_FEATURES
from ml.policy import recommend
from ml.predict import contributions, factors
from ml.preprocessing import BusinessRules

SERIES_DAYS = 56


def daily_series(activity: pd.DataFrame, queried: pd.DataFrame, contract: str, cutoff: date):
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


def data_quality(row: pd.Series, gps_state: str) -> dict:
    notes = []
    if gps_state != "observada":
        notes.append("Sin reportes GPS recientes: la estimación se apoya en pagos.")
    elif row.cobertura_28d < 0.8:
        notes.append(f"Cobertura GPS parcial ({row.cobertura_28d:.0%} de los días consultados).")
    if row.cuotas_vencidas < 4:
        notes.append("Historial de pagos corto (menos de 4 cuotas vencidas).")
    return {"level": "limitada" if notes else "suficiente", "notes": notes}


def build_records(
    model,
    columns: list[str],
    now: pd.DataFrame,
    background: pd.DataFrame,
    installments: pd.DataFrame,
    activity: pd.DataFrame,
    queried: pd.DataFrame,
    cutoff: date,
    rules: BusinessRules,
    policy: dict,
    alternatives: pd.DataFrame,
    priority_threshold: float | None = None,
) -> tuple[list[dict], Counter, pd.DataFrame]:
    """Devuelve (fichas ordenadas, factores principales de las alertas, aportes por variable).

    `now` son las variables de un único corte. Sin `priority_threshold` se prioriza la fracción
    configurada de los contratos aún prevenibles; con él (lotes pequeños), los que lo alcanzan.
    """
    contracts = list(now.index.get_level_values("id_contrato"))
    probabilities = pd.Series(model.predict_proba(now[columns])[:, 1], index=now.index)
    effects = contributions(model, now[columns], background[columns])
    overdue_now = now.dias_atraso_actual.droplevel("fecha_corte")
    moment = pd.Timestamp(cutoff)
    # Primero lo prevenible (por probabilidad) y después la mora vigente (por antigüedad).
    eligible = sorted(
        (item for item in contracts if overdue_now[item] < rules.delay_days),
        key=lambda item: (-probabilities[item, moment], item),
    )
    ordered = eligible + sorted(
        (item for item in contracts if overdue_now[item] >= rules.delay_days),
        key=lambda item: (-overdue_now[item], item),
    )
    # La capacidad de gestión preventiva es la fracción sobre los contratos aún prevenibles.
    if priority_threshold is None:
        # `todas`: el cupo se calcula sobre toda la cartera (denominador configurable).
        everyone = policy.get("evaluacion", {}).get("denominador") == "todas"
        base = len(ordered) if everyone else len(eligible)
        priority = set(eligible[: priority_size(base, rules.priority_fraction)])
    else:
        priority = {c for c in eligible if probabilities[c, moment] >= priority_threshold}
    history = {contract: group for contract, group in installments.groupby("id_contrato")}
    records, driver_counts = [], Counter()
    for contract in ordered:
        key = (contract, moment)
        row = now.loc[key]
        explained = factors(row, effects.loc[key])
        rising = [item["group"] for item in explained if item["direction"] == "aumenta"]
        overdue = int(row.dias_atraso_actual)
        series = daily_series(activity, queried, contract, cutoff)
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
        past = group[~group.refinanciada & (group.vencimiento < moment)]
        upcoming = group[
            ~group.refinanciada & (group.vencimiento >= moment) & group.completada.isna()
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
                "uncertainty": {
                    "low": round(float(alternatives.loc[key].min()), 6),
                    "high": round(float(alternatives.loc[key].max()), 6),
                    "models": int(alternatives.shape[1]),
                },
                "data_quality": data_quality(row, gps_state),
                "features": {
                    name: None if pd.isna(row[name]) else round(float(row[name]), 4)
                    for name in GPS_FEATURES
                },
            }
        )
    return records, driver_counts, effects
