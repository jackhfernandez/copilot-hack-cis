"""Variables por contrato y corte. Todo evento usado es estrictamente anterior al corte.

La fecha de corte precede a las cuotas que se predicen (vencen en o después del corte), por lo
que filtrar `< corte` cumple también la regla "solo información anterior al vencimiento".
"""

import numpy as np
import pandas as pd

from ml.preprocessing import SNAPSHOT_KEY, BusinessRules

PAYMENT_BASE = [
    "dias_atraso_actual",
    "cuotas_abiertas",
    "cuotas_vencidas",
    "antiguedad_dias",
    "tasa_tardias_total",
    "tasa_tardias_28d",
    "atraso_promedio_total",
    "atraso_promedio_28d",
    "atraso_maximo_56d",
    "tendencia_atraso",
    "dias_desde_ultimo_pago",
    "pagos_14d",
    "racha_puntual",
    "episodios_atraso",
]
PAYMENT_NEW = [
    "dias_desde_ultimo_vencimiento",
    "atraso_ultima_cuota",
    "atraso_medio_ult3",
    "tasa_atraso_3d_56d",
    "atraso_desviacion",
    "pagos_adelantados",
    "cuotas_con_pago_parcial",
    "tasa_pago_puntual",
]
GPS_BASE = [
    "cobertura_7d",
    "cobertura_28d",
    "dias_sin_reporte",
    "km_dia_7d",
    "km_dia_28d",
    "cambio_km",
    "dias_con_movimiento_7d",
    "cambio_dias_movimiento",
    "horas_activas_7d",
    "cambio_horas",
    "proporcion_nocturna_28d",
    "excesos_100km_28d",
    "bruscos_100km_28d",
]
GPS_NEW = [
    "km_dia_14d",
    "cambio_km_14d",
    "dias_con_movimiento_28d",
    "horas_activas_28d",
    "km_z_historial",
    "km_variabilidad_28d",
    "cambio_cobertura",
    "dias_bajo_uso_7d",
    "huecos_28d",
    "km_relativo_flota",
    "atraso_x_caida_km",
]
PAYMENT_FEATURES = PAYMENT_BASE + PAYMENT_NEW
GPS_FEATURES = GPS_BASE + GPS_NEW


def payment_features(history: dict, cutoff: np.datetime64, rules: BusinessRules) -> dict:
    day = np.timedelta64(1, "D")
    due, done, valid = history["due"], history["done"], history["valid"]
    # Una refinanciación solo se conoce cuando la cuota siguiente ya fue pagada antes del corte:
    # usar la marca final de la planilla en cortes anteriores filtraría información futura.
    reveal = history.get("reveal")
    if reveal is not None:
        valid = valid | ~(reveal < cutoff)
    first = history.get("first")
    ahead = valid & (due >= cutoff) & (done < cutoff)
    past = valid & (due < cutoff)
    partial = 0 if first is None else int((past & (first < cutoff) & ~(done < cutoff)).sum())
    due, done = due[past], done[past]
    # Un pago posterior al corte todavía no se conoce: la cuota se ve abierta.
    paid = done < cutoff
    delay = np.where(paid, (done - due) / day, (cutoff - due) / day).astype(float)
    delay = np.clip(delay, 0, None)
    age = ((cutoff - due) / day).astype(float)
    open_rows = ~paid
    late = delay > 0
    recent = age <= 28
    previous = (age > 28) & (age <= 56)
    eight = age <= 56

    def mean(values: np.ndarray) -> float:
        return float(values.mean()) if values.size else np.nan

    streak = 0
    for is_late, is_paid in zip(late[::-1], paid[::-1]):
        if is_late or not is_paid:
            break
        streak += 1
    severe = delay >= rules.delay_days
    return {
        "dias_desde_ultimo_vencimiento": float(age.min()) if age.size else np.nan,
        "atraso_ultima_cuota": float(delay[-1]) if delay.size else np.nan,
        "atraso_medio_ult3": mean(delay[-3:]),
        "tasa_atraso_3d_56d": mean(delay[eight] >= 3),
        "atraso_desviacion": float(delay[eight].std()) if eight.sum() > 1 else np.nan,
        "pagos_adelantados": float(ahead.sum()),
        "cuotas_con_pago_parcial": float(partial),
        "tasa_pago_puntual": mean(paid & ~late),
        "dias_atraso_actual": float(delay[open_rows].max()) if open_rows.any() else 0.0,
        "cuotas_abiertas": float(open_rows.sum()),
        "cuotas_vencidas": float(due.size),
        "antiguedad_dias": float(age.max()) if age.size else 0.0,
        "tasa_tardias_total": mean(late),
        "tasa_tardias_28d": mean(late[recent]),
        "atraso_promedio_total": mean(delay),
        "atraso_promedio_28d": mean(delay[recent]),
        "atraso_maximo_56d": float(delay[eight].max()) if eight.any() else np.nan,
        "tendencia_atraso": mean(delay[recent]) - mean(delay[previous]),
        "dias_desde_ultimo_pago": (
            float((cutoff - done[paid].max()) / day) if paid.any() else np.nan
        ),
        "pagos_14d": float((paid & ((cutoff - done) / day <= 14)).sum()),
        "racha_puntual": float(streak),
        "episodios_atraso": float(severe.sum()),
    }


def gps_features(
    activity: pd.DataFrame | None,
    queried: np.ndarray,
    cutoff: np.datetime64,
    rules: BusinessRules,
) -> dict:
    """Sin consultas no hay variables (NaN). Consultado sin reportes = cobertura 0."""
    values = dict.fromkeys(GPS_FEATURES, np.nan)
    day = np.timedelta64(1, "D")
    start = cutoff - rules.lookback_days * day
    week = cutoff - 7 * day
    fortnight = cutoff - 14 * day
    queried = queried[(queried >= start) & (queried < cutoff)]
    if not queried.size:
        return values
    if activity is None:
        observed = pd.DataFrame(columns=["fecha"])
    else:
        observed = activity[(activity.fecha >= start) & (activity.fecha < cutoff)]
    dates = observed.fecha.to_numpy(dtype="datetime64[ns]")
    recent_mask = dates >= week
    queried_week = int((queried >= week).sum())
    values["cobertura_28d"] = min(1.0, len(observed) / queried.size)
    if queried_week:
        values["cobertura_7d"] = min(1.0, int(recent_mask.sum()) / queried_week)
    values["dias_sin_reporte"] = (
        float((cutoff - dates.max()) / day) - 1 if dates.size else float(rules.lookback_days)
    )
    if queried_week:
        values["cambio_cobertura"] = values["cobertura_7d"] - values["cobertura_28d"]
    # Huecos: tramos de días consultados sin ningún reporte dentro de la ventana.
    silent = ~np.isin(np.sort(queried), dates)
    values["huecos_28d"] = float((silent & ~np.r_[False, silent[:-1]]).sum())
    if not len(observed):
        return values
    recent = observed[recent_mask]
    before = observed[~recent_mask]

    def per_day(frame: pd.DataFrame, column: str) -> float:
        return float(frame[column].astype(float).mean()) if len(frame) else np.nan

    def change(column: str) -> float:
        now, then = per_day(recent, column), per_day(before, column)
        return (now - then) / (then + 1e-9) if then > 0 else np.nan

    km = float(observed.km.sum())
    km14 = per_day(observed[dates >= fortnight], "km")
    older = per_day(observed[dates < fortnight], "km")
    mean_km = per_day(observed, "km")
    values.update(
        km_dia_14d=km14,
        cambio_km_14d=(km14 - older) / older if older > 0 else np.nan,
        dias_con_movimiento_28d=per_day(observed, "movimiento"),
        horas_activas_28d=per_day(observed, "horas_activas"),
        km_variabilidad_28d=(
            float(observed.km.astype(float).std()) / mean_km
            if len(observed) > 1 and mean_km > 0
            else np.nan
        ),
    )
    # Cambio frente al historial propio: todo lo anterior a la última semana.
    own = activity[activity.fecha < week].km.astype(float)
    if len(own) >= 7 and len(recent):
        spread = float(own.std())
        values["km_z_historial"] = (per_day(recent, "km") - float(own.mean())) / (spread + 5.0)
        low = 0.2 * float(own.median())
        values["dias_bajo_uso_7d"] = float((recent.km.astype(float) < low).mean())
    values.update(
        km_dia_7d=per_day(recent, "km"),
        km_dia_28d=per_day(observed, "km"),
        cambio_km=change("km"),
        dias_con_movimiento_7d=per_day(recent, "movimiento"),
        cambio_dias_movimiento=change("movimiento"),
        horas_activas_7d=per_day(recent, "horas_activas"),
        cambio_horas=change("horas_activas"),
    )
    if km > 0:
        values.update(
            proporcion_nocturna_28d=float(observed.km_noche.sum()) / km,
            excesos_100km_28d=float(observed.excesos.sum()) * 100 / km,
            bruscos_100km_28d=float(observed.bruscos.sum()) * 100 / km,
        )
    return values


def refinance_reveal(group: pd.DataFrame) -> np.ndarray:
    """Para cada cuota refinanciada, primera fecha de pago de la cuota siguiente."""
    columns = [c for c in ("primer_pago", "completada") if c in group]
    paid = group[columns].min(axis=1).to_numpy(dtype="datetime64[ns]")
    none = np.datetime64("NaT", "ns")
    following = np.r_[paid[1:], np.array([none])]
    return np.where(group.refinanciada.to_numpy(dtype=bool), following, none)


def build_features(
    snapshots: pd.DataFrame,
    installments: pd.DataFrame,
    activity: pd.DataFrame,
    coverage: pd.DataFrame,
    rules: BusinessRules,
) -> pd.DataFrame:
    snapshots = snapshots[SNAPSHOT_KEY].copy()
    snapshots["fecha_corte"] = pd.to_datetime(snapshots["fecha_corte"])
    histories = {
        contract: {
            "due": group.vencimiento.to_numpy(dtype="datetime64[ns]"),
            "done": group.completada.to_numpy(dtype="datetime64[ns]"),
            "valid": ~group.refinanciada.to_numpy(dtype=bool),
            "reveal": refinance_reveal(group),
            "first": group.primer_pago.to_numpy(dtype="datetime64[ns]")
            if "primer_pago" in group
            else None,
        }
        for contract, group in installments.sort_values("vencimiento").groupby("id_contrato")
    }
    empty = {
        "due": np.array([], dtype="datetime64[ns]"),
        "done": np.array([], dtype="datetime64[ns]"),
        "valid": np.array([], dtype=bool),
    }
    daily = {contract: group for contract, group in activity.groupby("id_contrato")}
    queried = {
        contract: group.fecha.to_numpy(dtype="datetime64[ns]")
        for contract, group in coverage.groupby("id_contrato")
    }
    records = []
    for row in snapshots.itertuples(index=False):
        cutoff = np.datetime64(row.fecha_corte, "ns")
        records.append(
            payment_features(histories.get(row.id_contrato, empty), cutoff, rules)
            | gps_features(
                daily.get(row.id_contrato),
                queried.get(row.id_contrato, np.array([], dtype="datetime64[ns]")),
                cutoff,
                rules,
            )
        )
    result = pd.DataFrame(
        records,
        index=pd.MultiIndex.from_frame(snapshots),
        columns=PAYMENT_FEATURES + GPS_FEATURES,
    ).astype(float)
    # Comparación entre vehículos del mismo corte: solo usa datos anteriores a ese corte.
    fleet = result.km_dia_7d.groupby(level="fecha_corte").transform("median")
    result["km_relativo_flota"] = result.km_dia_7d / fleet.where(fleet > 0)
    drop = (-result.cambio_km).clip(lower=0, upper=1)
    result["atraso_x_caida_km"] = result.dias_atraso_actual * drop
    return result


def quality_report(features: pd.DataFrame, target: pd.Series | None = None) -> list[dict]:
    """Faltantes, rangos y utilidad básica de cada variable (solo agregados)."""
    report = []
    ratios = {"cobertura_7d", "cobertura_28d", "proporcion_nocturna_28d"}
    for column in features.columns:
        values = features[column]
        present = values.dropna()
        issues = []
        if present.empty:
            issues.append("sin datos")
        elif present.nunique() == 1:
            issues.append("constante")
        if np.isinf(present).any():
            issues.append("infinitos")
        if column in ratios and not present.between(0, 1.0001).all():
            issues.append("fuera de rango")
        if values.isna().mean() > 0.5:
            issues.append("más de 50% faltante")
        item = {
            "feature": column,
            "group": "gps" if column in GPS_FEATURES else "pagos",
            "missing": round(float(values.isna().mean()), 4),
            "unique": int(present.nunique()),
            "issues": issues,
        }
        if target is not None:
            labeled = target.dropna().astype(int)
            sample = values.reindex(labeled.index)
            positive, negative = sample[labeled == 1].dropna(), sample[labeled == 0].dropna()
            spread = sample.std()
            item["mean_positive"] = _rounded(positive.mean())
            item["mean_negative"] = _rounded(negative.mean())
            item["standardized_difference"] = (
                _rounded((positive.mean() - negative.mean()) / spread) if spread > 0 else None
            )
        report.append(item)
    return report


def _rounded(value: float) -> float | None:
    return None if pd.isna(value) else round(float(value), 4)
