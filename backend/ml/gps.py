"""Convierte la caché GPS en actividad diaria por vehículo, sin ubicaciones.

Un día sin reportes no genera fila de actividad: es "sin señal", nunca cero kilómetros.
`consultado` indica qué días cubrió realmente la API, para distinguirlo de "no descargado".
"""

import gzip
import json
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ml.download import cached_windows, safe_name

DAILY_COLUMNS = [
    "id_contrato",
    "fecha",
    "puntos",
    "km",
    "horas_activas",
    "km_noche",
    "excesos",
    "bruscos",
    "movimiento",
]
COVERAGE_COLUMNS = ["id_contrato", "fecha"]
MAX_GAP_SECONDS = 300
MAX_DAILY_KM = 1000


def served_days(desde: str, hasta: str) -> list[pd.Timestamp]:
    """Días de Lima que la API confirmó (al menos la mitad del día)."""
    try:
        first, last = (
            datetime.fromisoformat(value.replace("Z", "+00:00")) for value in (desde, hasta)
        )
    except (AttributeError, ValueError):
        return []
    lima = timedelta(hours=-5)
    first = (first + lima).replace(tzinfo=None)
    last = (last + lima).replace(tzinfo=None)
    day = pd.Timestamp(first.date())
    days = []
    while day <= pd.Timestamp(last.date()):
        overlap = min(pd.Timestamp(last), day + pd.Timedelta(days=1)) - max(
            pd.Timestamp(first), day
        )
        if overlap >= pd.Timedelta(hours=12):
            days.append(day)
        day += pd.Timedelta(days=1)
    return days


def daily_activity(points: pd.DataFrame, events: pd.DataFrame, rules: dict) -> pd.DataFrame:
    """`points`: t, speed, moving, odometer, harsh. `events`: id, type, message, time."""
    if points.empty:
        return pd.DataFrame(columns=DAILY_COLUMNS[1:])
    points = points.copy()
    points["t"] = pd.to_datetime(points["t"], errors="coerce", format="ISO8601")
    # Reportes duplicados en el tiempo: se conserva uno por instante.
    points = points.dropna(subset=["t"]).sort_values("t").drop_duplicates("t", keep="last")
    for column in ("speed", "odometer", "harsh"):
        points[column] = pd.to_numeric(points[column], errors="coerce")
    points["fecha"] = points.t.dt.normalize()
    threshold = rules["velocidad_movimiento_kmh"]
    flag = points.moving.map({True: True, False: False}).fillna(False).astype(bool)
    points["en_movimiento"] = points.speed.ge(threshold) | (flag & points.speed.gt(0))
    gap = points.groupby("fecha").t.diff().dt.total_seconds()
    step = points.speed.fillna(0) * gap.where(gap.le(MAX_GAP_SECONDS), 0).fillna(0) / 3600
    points["km_velocidad"] = step.where(points.en_movimiento, 0)
    hour = points.t.dt.hour
    night = (hour >= rules["hora_inicio_noche"]) | (hour < rules["hora_fin_noche"])
    points["km_noche_velocidad"] = points.km_velocidad.where(night, 0)
    points["hora_activa"] = hour.where(points.en_movimiento)
    fast = points.speed.gt(rules["velocidad_exceso_kmh"])
    # Un exceso sostenido cuenta una vez, no una vez por punto reportado.
    points["inicio_exceso"] = fast & ~fast.shift(fill_value=False)

    grouped = points.groupby("fecha")
    daily = grouped.agg(
        puntos=("t", "size"),
        km_velocidad=("km_velocidad", "sum"),
        horas_activas=("hora_activa", "nunique"),
        km_noche_velocidad=("km_noche_velocidad", "sum"),
        excesos=("inicio_exceso", "sum"),
        bruscos=("harsh", "sum"),
        movimiento=("en_movimiento", "any"),
        odo_min=("odometer", "min"),
        odo_max=("odometer", "max"),
        odo_n=("odometer", "count"),
    )
    odometer = (daily.odo_max - daily.odo_min).where(daily.odo_n >= 2)
    odometer = odometer.where(odometer.between(0, MAX_DAILY_KM))
    # Odómetro (distancia acumulada) cuando es utilizable; si no, velocidad por intervalo.
    daily["km"] = odometer.fillna(daily.km_velocidad)
    share = daily.km_noche_velocidad / daily.km_velocidad.where(daily.km_velocidad > 0)
    daily["km_noche"] = daily.km * share.fillna(0)

    if not events.empty:
        events = events.drop_duplicates(subset=["id", "type", "time"]).copy()
        local = pd.to_datetime(events.time, errors="coerce", utc=True, format="mixed")
        events["fecha"] = (local - pd.Timedelta(hours=5)).dt.tz_localize(None).dt.normalize()
        harsh = events[events.message.astype(str).str.len() > 0].groupby("fecha").size()
        daily["bruscos"] = np.maximum(daily.bruscos.fillna(0), harsh.reindex(daily.index).fillna(0))
    return daily.reset_index()[DAILY_COLUMNS[1:]]


def load_cache(cache: Path, contracts: list[str], rules: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Devuelve (actividad diaria, días consultados). Archivos ilegibles se omiten."""
    activity, coverage = [], []
    for contract in contracts:
        points, events, days = [], [], set()
        for _, _, path in cached_windows(cache / safe_name(contract)):
            try:
                with gzip.open(path, "rt", encoding="utf-8") as file:
                    payload = json.load(file)
            except (OSError, ValueError):
                continue
            points.extend(payload["points"])
            events.extend(payload["events"])
            days.update(served_days(payload["desde"], payload["hasta"]))
        coverage.extend((contract, day) for day in sorted(days))
        daily = daily_activity(
            pd.DataFrame(points, columns=["t", "speed", "moving", "odometer", "harsh"]),
            pd.DataFrame(events, columns=["id", "type", "message", "time", "duration"]),
            rules,
        )
        if not daily.empty:
            activity.append(daily.assign(id_contrato=contract))
    frame = (
        pd.concat(activity, ignore_index=True)[DAILY_COLUMNS]
        if activity
        else pd.DataFrame(columns=DAILY_COLUMNS)
    )
    return frame, pd.DataFrame(coverage, columns=COVERAGE_COLUMNS)
