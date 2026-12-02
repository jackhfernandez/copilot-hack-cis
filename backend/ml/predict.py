"""Inferencia, explicaciones en lenguaje de cobranza y CSV oficial."""

import numpy as np
import pandas as pd

from ml.models import logit
from ml.preprocessing import SNAPSHOT_KEY

# variable -> (grupo, etiqueta, formato del valor)
EXPLANATIONS = {
    "dias_atraso_actual": ("pagos", "Atraso vigente al corte", "{:.0f} días"),
    "cuotas_abiertas": ("pagos", "Cuotas vencidas sin completar", "{:.0f}"),
    "cuotas_vencidas": ("pagos", "Cuotas vencidas en su historial", "{:.0f}"),
    "antiguedad_dias": ("pagos", "Antigüedad del contrato", "{:.0f} días"),
    "tasa_tardias_total": ("pagos", "Cuotas pagadas con atraso (historial)", "{:.0%}"),
    "tasa_tardias_28d": ("pagos", "Cuotas con atraso en 4 semanas", "{:.0%}"),
    "atraso_promedio_total": ("pagos", "Atraso promedio histórico", "{:.1f} días"),
    "atraso_promedio_28d": ("pagos", "Atraso promedio en 4 semanas", "{:.1f} días"),
    "atraso_maximo_56d": ("pagos", "Mayor atraso en 8 semanas", "{:.0f} días"),
    "tendencia_atraso": ("pagos", "Cambio reciente del atraso", "{:+.1f} días"),
    "dias_desde_ultimo_pago": ("pagos", "Días desde el último pago", "{:.0f} días"),
    "pagos_14d": ("pagos", "Pagos completados en 14 días", "{:.0f}"),
    "racha_puntual": ("pagos", "Cuotas puntuales consecutivas", "{:.0f}"),
    "episodios_atraso": ("pagos", "Cuotas que superaron el umbral de atraso", "{:.0f}"),
    "dias_desde_ultimo_vencimiento": ("pagos", "Días desde el último vencimiento", "{:.0f}"),
    "atraso_ultima_cuota": ("pagos", "Atraso de la última cuota vencida", "{:.0f} días"),
    "atraso_medio_ult3": ("pagos", "Atraso promedio de las 3 últimas cuotas", "{:.1f} días"),
    "tasa_atraso_3d_56d": ("pagos", "Cuotas con 3+ días de atraso en 8 semanas", "{:.0%}"),
    "atraso_desviacion": ("pagos", "Irregularidad de pago en 8 semanas", "{:.1f} días"),
    "pagos_adelantados": ("pagos", "Cuotas pagadas por adelantado", "{:.0f}"),
    "cuotas_con_pago_parcial": ("pagos", "Cuotas abiertas con pago parcial", "{:.0f}"),
    "tasa_pago_puntual": ("pagos", "Cuotas pagadas a tiempo", "{:.0%}"),
    "km_dia_14d": ("actividad", "Km por día con señal (14 días)", "{:.0f} km"),
    "cambio_km_14d": ("actividad", "Cambio de kilometraje en 2 semanas", "{:+.0%}"),
    "dias_con_movimiento_28d": ("actividad", "Días con movimiento (28 días)", "{:.0%}"),
    "horas_activas_28d": ("actividad", "Horas activas por día (28 días)", "{:.1f} h"),
    "km_z_historial": ("actividad", "Uso reciente frente a su historial", "{:+.1f} desviaciones"),
    "km_variabilidad_28d": ("actividad", "Variabilidad del kilometraje diario", "{:.2f}"),
    "cambio_cobertura": ("senal", "Cambio reciente de cobertura GPS", "{:+.0%}"),
    "dias_bajo_uso_7d": ("actividad", "Días de uso muy bajo (7 días)", "{:.0%}"),
    "huecos_28d": ("senal", "Cortes de señal en 28 días", "{:.0f}"),
    "km_relativo_flota": ("actividad", "Kilometraje frente a la mediana de la flota", "{:.2f}x"),
    "atraso_x_caida_km": ("actividad", "Atraso vigente junto a caída de uso", "{:.1f}"),
    "horizonte_dias": ("pagos", "Días entre el corte y el vencimiento", "{:.0f} días"),
    "semana_horizonte": ("pagos", "Semana de la cuota tras el corte", "{:.0f}"),
    "dia_semana_venc": ("pagos", "Día de la semana del vencimiento", "{:.0f}"),
    "cuota_numero": ("pagos", "Número de cuota del contrato", "{:.0f}"),
    "pagada_antes": ("pagos", "Cuota ya pagada por adelantado", "{:.0f}"),
    "pago_parcial_antes": ("pagos", "Pago parcial previo en esta cuota", "{:.0f}"),
    "dias_pago_adelantado": ("pagos", "Días de adelanto del primer pago", "{:.0f} días"),
    "otra_cuota_pagada_antes": ("pagos", "La otra cuota del periodo ya está pagada", "{:.0f}"),
    "gps_dias_posteriores": ("senal", "Días de GPS posteriores al corte usados", "{:.0f}"),
    "cobertura_7d": ("senal", "Cobertura GPS en 7 días", "{:.0%}"),
    "cobertura_28d": ("senal", "Cobertura GPS en 28 días", "{:.0%}"),
    "dias_sin_reporte": ("senal", "Días sin reportes GPS antes del corte", "{:.0f}"),
    "km_dia_7d": ("actividad", "Km por día con señal (7 días)", "{:.0f} km"),
    "km_dia_28d": ("actividad", "Km por día con señal (28 días)", "{:.0f} km"),
    "cambio_km": ("actividad", "Cambio de kilometraje frente a semanas previas", "{:+.0%}"),
    "dias_con_movimiento_7d": ("actividad", "Días con movimiento (7 días)", "{:.0%}"),
    "cambio_dias_movimiento": ("actividad", "Cambio en días con movimiento", "{:+.0%}"),
    "horas_activas_7d": ("actividad", "Horas activas por día (7 días)", "{:.1f} h"),
    "cambio_horas": ("actividad", "Cambio de horas activas", "{:+.0%}"),
    "proporcion_nocturna_28d": ("actividad", "Kilometraje nocturno", "{:.0%}"),
    "excesos_100km_28d": ("actividad", "Excesos de velocidad por 100 km", "{:.1f}"),
    "bruscos_100km_28d": ("actividad", "Maniobras bruscas por 100 km", "{:.1f}"),
}


def contributions(model, features: pd.DataFrame, background: pd.DataFrame) -> pd.DataFrame:
    """Aporte (log-odds o probabilidad) de cada variable a cada predicción."""
    model = getattr(model, "estimator_for_explanation", model)
    columns = list(features.columns)
    if getattr(model, "explain_by_occlusion", False):
        return occlusion(model, features, background)
    if hasattr(model, "named_steps") and "logisticregression" in model.named_steps:
        transform = model[:-1]
        values = transform.transform(features)
        center = transform.transform(background).mean(axis=0)
        effect = (values - center) * model[-1].coef_[0]
        result = effect[:, : len(columns)]
        # Los indicadores de faltante se suman a la variable que representan.
        indicator = model.named_steps["simpleimputer"].indicator_
        if indicator is not None:
            for position, column in enumerate(indicator.features_):
                result[:, column] += effect[:, len(columns) + position]
    else:
        import shap

        if hasattr(model, "named_steps"):
            transform = model[:-1]
            estimator = model[-1]
            values = np.asarray(
                shap.TreeExplainer(estimator).shap_values(transform.transform(features))
            )
            values = values[..., 1] if values.ndim == 3 else values
            result = values[:, : len(columns)].copy()
            indicator = model.named_steps["simpleimputer"].indicator_
            if indicator is not None:
                for position, column in enumerate(indicator.features_):
                    result[:, column] += values[:, len(columns) + position]
        else:
            result = np.asarray(shap.TreeExplainer(model).shap_values(features))
            result = result[..., 1] if result.ndim == 3 else result
    return pd.DataFrame(result, index=features.index, columns=columns)


def occlusion(model, features: pd.DataFrame, background: pd.DataFrame) -> pd.DataFrame:
    """Cambio en log-odds al reemplazar cada variable por su valor típico (modelos combinados)."""

    def score(frame: pd.DataFrame) -> np.ndarray:
        return logit(model.predict_proba(frame)[:, 1])

    typical = background[features.columns].median()
    base = score(features)
    effects = {
        column: base - score(features.assign(**{column: typical[column]}))
        for column in features.columns
    }
    return pd.DataFrame(effects, index=features.index, columns=features.columns)


def factors(values: pd.Series, effects: pd.Series, limit: int = 5) -> list[dict]:
    ordered = effects.reindex(effects.abs().sort_values(ascending=False).index)
    result = []
    for name, effect in ordered.items():
        if abs(effect) < 1e-6 or len(result) >= limit:
            break
        group, label, pattern = EXPLANATIONS[name]
        value = values[name]
        text = "sin dato" if pd.isna(value) else pattern.format(value)
        result.append(
            {
                "feature": name,
                "group": group,
                "label": label,
                "direction": "aumenta" if effect > 0 else "reduce",
                "detail": f"{label}: {text}.",
                "weight": round(float(abs(effect)), 5),
            }
        )
    return result


def evaluation_csv(
    evaluation: pd.DataFrame, predictions: pd.Series, probability_column: str = "prob_atraso"
) -> str:
    """Una salida por cada fila de evaluación, en el orden de entrada."""
    if not probability_column or probability_column in SNAPSHOT_KEY:
        raise ValueError("Nombre de columna de probabilidad inválido.")
    rows = evaluation[SNAPSHOT_KEY].copy()
    keys = rows.assign(fecha_corte=pd.to_datetime(rows.fecha_corte, utc=True, errors="raise"))
    keys = pd.MultiIndex.from_frame(keys)
    if not predictions.index.is_unique:
        raise ValueError("Las predicciones deben ser únicas por contrato y corte.")
    aligned = predictions.reindex(keys)
    if not aligned.between(0, 1).all():
        raise ValueError("Cada fila de evaluación necesita una probabilidad válida.")
    rows[probability_column] = aligned.to_numpy()
    return rows.to_csv(index=False)
