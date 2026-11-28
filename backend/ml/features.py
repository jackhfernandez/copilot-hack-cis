"""Variables agregadas por contrato y corte, sin coordenadas ni inferencia de rutinas."""

from datetime import timedelta

import pandas as pd

from ml.preprocessing import SNAPSHOT_KEY, BusinessRules, normalize

PAYMENT_FEATURES = ["pagos_observados", "atraso_promedio", "fraccion_pagos_tardios"]
GPS_FEATURES = ["dias_con_senal", "cobertura_gps", "distancia_viajes_km", "distancia_io16_km"]
TRACKER_FEATURES = ["producto", "modelo_rastreador"]


def build_features(
    snapshots: pd.DataFrame,
    payments: pd.DataFrame,
    rules: BusinessRules,
    *,
    trips: pd.DataFrame | None = None,
    gps_points: pd.DataFrame | None = None,
) -> pd.DataFrame:
    advanced = trips is not None or gps_points is not None
    metadata = TRACKER_FEATURES if advanced else []
    snapshots = normalize(
        snapshots[SNAPSHOT_KEY + ["fecha_vencimiento", *metadata]],
        ["fecha_corte", "fecha_vencimiento"],
        SNAPSHOT_KEY,
    )
    payments = normalize(
        payments[["id_pago", "id_contrato", "fecha_pago", "fecha_vencimiento"]],
        ["fecha_pago", "fecha_vencimiento"],
        ["id_pago"],
    )
    if advanced:
        if trips is None or gps_points is None:
            raise ValueError("El modelo avanzado requiere viajes y puntos GPS, incluso vacíos.")
        trips = normalize(
            trips[["id_viaje", "id_contrato", "fecha_inicio", "fecha_fin", "distance"]],
            ["fecha_inicio", "fecha_fin"],
            ["id_viaje"],
        )
        gps_points = normalize(
            gps_points[["id_punto", "id_contrato", "fecha_gps", "io16"]],
            ["fecha_gps"],
            ["id_punto"],
        )
    payment_groups = payments.groupby("id_contrato").indices
    trip_groups = {} if trips is None else trips.groupby("id_contrato").indices
    point_groups = {} if gps_points is None else gps_points.groupby("id_contrato").indices
    records = []
    for row in snapshots.itertuples(index=False):
        cutoff = min(row.fecha_corte, row.fecha_vencimiento)
        recent = payments.iloc[payment_groups.get(row.id_contrato, [])]
        recent = recent[(recent.fecha_pago < cutoff) & (recent.fecha_vencimiento < cutoff)]
        delays = (recent.fecha_pago - recent.fecha_vencimiento).dt.days.clip(lower=0)
        values = dict(zip(PAYMENT_FEATURES, [len(delays), delays.mean(), delays.gt(0).mean()]))
        if advanced:
            start = cutoff - timedelta(days=rules.lookback_days)
            points = gps_points.iloc[point_groups.get(row.id_contrato, [])]
            points = points[(points.fecha_gps >= start) & (points.fecha_gps < cutoff)]
            contract_trips = trips.iloc[trip_groups.get(row.id_contrato, [])]
            contract_trips = contract_trips[
                (contract_trips.fecha_inicio >= start)
                & (contract_trips.fecha_fin >= contract_trips.fecha_inicio)
                & (contract_trips.fecha_fin < cutoff)
            ]
            # Intervalos de 24 horas anclados al inicio; no se infieren días inactivos.
            observed_days = ((points.fecha_gps - start).dt.days).nunique()
            values.update(
                dias_con_senal=observed_days,
                cobertura_gps=observed_days / rules.lookback_days,
                distancia_viajes_km=contract_trips.distance.sum(min_count=1),
                distancia_io16_km=points.io16.sum(min_count=1) / 1000,
                producto=row.producto,
                modelo_rastreador=row.modelo_rastreador,
            )
        records.append(values)
    return pd.DataFrame(
        records,
        index=pd.MultiIndex.from_frame(snapshots[SNAPSHOT_KEY]),
        columns=[*PAYMENT_FEATURES, *(GPS_FEATURES + metadata if advanced else [])],
    )
