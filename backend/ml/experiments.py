"""Segunda fase experimental: ideas nuevas evaluadas SOLO en cortes de desarrollo.

Regla de aceptación fijada antes de ejecutar: frente al modelo operativo, el puntaje de
desarrollo debe subir al menos 0,01, el Recall@20% igualar o ganar en la mayoría de cortes y la
diferencia ser positiva en 80% o más de las remuestras por contrato. Solo un candidato aceptado
se mide después en los cortes de prueba (para informar, nunca para elegir).

    python -m ml.experiments            (guarda salidas/experimentos.json)
"""

import json
import time
from datetime import date

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score

from ml.evaluate import recall_at_priority
from ml.features import GPS_FEATURES, PAYMENT_FEATURES, refinance_reveal
from ml.models import Candidate, Ensemble, build, candidate
from ml.train import folds, merit, out_of_time, score_metrics, weekly_recall
from ml.validation import paired_bootstrap

DAY = np.timedelta64(1, "D")
MIN_GAIN = 0.01

THRESHOLD = [
    "dias_proximo_vencimiento",
    "dias_para_umbral",
    "prob_historica_superar",
    "racha_con_atraso",
    "dias_desde_episodio",
    "proporcion_abiertas",
]
SEGMENTS = ["segmento_al_dia", "perfil_historico"]
ANOMALY = [
    "z_km_3d",
    "z_km_7d",
    "z_horas_7d",
    "pendiente_km_14d",
    "pendiente_km_28d",
    "racha_bajo_uso",
    "recuperacion_uso",
    "km_antes_vencimiento",
    "km_desde_vencimiento",
    "cambio_volatilidad",
]
INTERACTIONS = ["atraso_x_z_km", "abiertas_x_caida", "umbral_x_z_km"]


def payment_extras(history: pd.DataFrame, cutoff: np.datetime64, delay_days: int) -> dict:
    due = history.vencimiento.to_numpy(dtype="datetime64[ns]")
    done = history.completada.to_numpy(dtype="datetime64[ns]")
    valid = ~history.refinanciada.to_numpy(dtype=bool) | ~(refinance_reveal(history) < cutoff)
    past = valid & (due < cutoff)
    due, done = due[past], done[past]
    if not due.size:
        return dict.fromkeys(THRESHOLD + SEGMENTS, np.nan)
    paid = done < cutoff
    delay = np.where(paid, (done - due) / DAY, (cutoff - due) / DAY).astype(float).clip(0)
    current = float(delay[~paid].max()) if (~paid).any() else 0.0
    upcoming = float((7 - (cutoff - due.max()) / DAY) % 7)
    # De las cuotas ya resueltas que llegaron al atraso actual, cuántas superaron el umbral.
    resolved = delay[paid | (delay >= delay_days)]
    reached = resolved[resolved >= max(current, 1)]
    chance = (float((reached >= delay_days).sum()) + 1.0) / (reached.size + 4.0)
    streak = 0
    for value in delay[::-1]:
        if value <= 0:
            break
        streak += 1
    severe = due[delay >= delay_days]
    rate = float((delay >= 3).mean())
    return {
        "dias_proximo_vencimiento": upcoming,
        "dias_para_umbral": delay_days - current if current else upcoming + delay_days,
        "prob_historica_superar": chance,
        "racha_con_atraso": float(streak),
        "dias_desde_episodio": float((cutoff - severe.max()) / DAY) if severe.size else np.nan,
        "proporcion_abiertas": float((~paid).mean()),
        "segmento_al_dia": float(current == 0),
        "perfil_historico": 0.0 if rate == 0 else 1.0 if rate < 0.25 else 2.0,
    }


def _slope(days: np.ndarray, values: np.ndarray) -> float:
    if values.size < 5 or values.mean() <= 0:
        return np.nan
    return float(np.polyfit(days, values, 1)[0] / values.mean())


def activity_extras(
    activity: pd.DataFrame | None, last_due: np.datetime64, cutoff: np.datetime64
) -> dict:
    """Cambios frente al historial del propio vehículo; sin horarios ni ubicaciones."""
    values = dict.fromkeys(ANOMALY, np.nan)
    if activity is None:
        return values
    dates = activity.fecha.to_numpy(dtype="datetime64[ns]")
    keep = dates < cutoff
    dates = dates[keep]
    km = activity.km.to_numpy(float)[keep]
    hours = activity.horas_activas.to_numpy(float)[keep]
    if dates.size < 7:
        return values
    age = ((cutoff - dates) / DAY).astype(float)
    base = age > 7
    if base.sum() >= 7:
        for name, series, window in (
            ("z_km_3d", km, 3),
            ("z_km_7d", km, 7),
            ("z_horas_7d", hours, 7),
        ):
            recent = series[age <= window]
            if recent.size:
                center = np.median(series[base])
                spread = 1.4826 * np.median(np.abs(series[base] - center))
                values[name] = float((recent.mean() - center) / (spread + 1.0))
        if km[age <= 7].size > 2:
            values["cambio_volatilidad"] = float(km[age <= 7].std() / (km[base].std() + 1.0))
    for name, window in (("pendiente_km_14d", 14), ("pendiente_km_28d", 28)):
        inside = age <= window
        values[name] = _slope(-age[inside], km[inside])
    usual = float(np.median(km))
    if usual > 0:
        low = km[np.argsort(dates)][::-1] < 0.5 * usual
        values["racha_bajo_uso"] = float(low.argmin() if not low.all() else low.size)
        two = km[age <= 14]
        last3 = km[age <= 3]
        if two.size >= 7 and last3.size:
            rolling = pd.Series(km[np.argsort(dates)][-14:]).rolling(3).mean().min()
            values["recuperacion_uso"] = float((last3.mean() - rolling) / usual)
        if not np.isnat(last_due):
            before = km[(dates >= last_due - 3 * DAY) & (dates < last_due)]
            after = km[dates >= last_due]
            if before.size:
                values["km_antes_vencimiento"] = float(before.mean() / usual)
            if after.size:
                values["km_desde_vencimiento"] = float(after.mean() / usual)
    return values


def extra_features(data) -> pd.DataFrame:
    histories = {c: g.sort_values("vencimiento") for c, g in data.installments.groupby(
        "id_contrato")}
    daily = {c: g for c, g in data.activity.groupby("id_contrato")}
    rows = []
    for contract, moment in data.features.index:
        cutoff = np.datetime64(moment, "ns")
        history = histories[contract]
        due = history.vencimiento.to_numpy(dtype="datetime64[ns]")
        before = due[due < cutoff]
        last_due = before.max() if before.size else np.datetime64("NaT", "ns")
        rows.append(
            payment_extras(history, cutoff, data.rules.delay_days)
            | activity_extras(daily.get(contract), last_due, cutoff)
        )
    result = pd.DataFrame(rows, index=data.features.index)
    low = result.z_km_7d.clip(upper=0)
    result["atraso_x_z_km"] = data.features.dias_atraso_actual * -low
    result["abiertas_x_caida"] = data.features.cuotas_abiertas * -low
    result["umbral_x_z_km"] = result.dias_para_umbral * result.z_km_7d
    return result.astype(float)


TRIO = [
    candidate("catboost_d3", "catboost", {"depth": 3}, True),
    candidate("lightgbm_base", "lightgbm", {"min_child_samples": 40, "reg_lambda": 5.0}, True),
    candidate(
        "xgboost_base", "xgboost", {"min_child_weight": 8, "reg_lambda": 5.0}, True
    ),
]
BLEND = Candidate("trio", "Ensamble", lambda: Ensemble([c.build for c in TRIO]), True)


class Specialists:
    """Un modelo para contratos al día y otro para los que ya tienen atraso menor."""

    def fit(self, features, target):
        late = features.dias_atraso_actual > 0
        self.parts = {
            flag: BLEND.build().fit(features[late == flag], target[late == flag])
            for flag in (False, True)
        }
        return self

    def predict_proba(self, features):
        late = (features.dias_atraso_actual > 0).to_numpy()
        result = np.zeros((len(features), 2))
        for flag, model in self.parts.items():
            if (late == flag).any():
                result[late == flag] = model.predict_proba(features[late == flag])
        return result


class Rankers:
    """Modelos que optimizan el orden dentro de cada corte; se promedian posiciones."""

    def fit(self, features, target):
        from catboost import CatBoostRanker, Pool
        from lightgbm import LGBMRanker
        from xgboost import XGBRanker

        order = np.argsort(features.index.get_level_values("fecha_corte"), kind="stable")
        x, y = features.iloc[order], target.iloc[order]
        groups = pd.factorize(x.index.get_level_values("fecha_corte"))[0]
        sizes = np.bincount(groups)
        cat = CatBoostRanker(
            iterations=250, depth=3, learning_rate=0.03, random_seed=42, thread_count=8,
            verbose=False, allow_writing_files=False, loss_function="YetiRank",
        )
        cat.fit(Pool(x, y, group_id=groups))
        light = LGBMRanker(
            n_estimators=200, learning_rate=0.02, num_leaves=7, min_child_samples=40,
            reg_lambda=5.0, random_state=42, n_jobs=8, verbose=-1, deterministic=True,
            force_col_wise=True,
        ).fit(x, y, group=sizes)
        xgb = XGBRanker(
            n_estimators=200, learning_rate=0.02, max_depth=3, min_child_weight=8,
            reg_lambda=5.0, random_state=42, n_jobs=8, objective="rank:pairwise",
        ).fit(x, y, group=sizes)
        self.members = [cat, light, xgb]
        return self

    def predict_proba(self, features):
        # Puntaje de orden (no es probabilidad): solo sirve para medir Recall@20%.
        ranks = [pd.Series(m.predict(features)).rank(pct=True) for m in self.members]
        score = np.mean(ranks, axis=0)
        return np.column_stack([1 - score, score])


def blend_ranks(first: pd.DataFrame, second: pd.DataFrame) -> pd.DataFrame:
    merged = first.merge(second, on=["id_contrato", "fecha_corte", "target"])
    ranks = [
        merged.groupby("fecha_corte")[c].rank(pct=True)
        for c in ("probability_x", "probability_y")
    ]
    return merged.assign(probability=(ranks[0] + ranks[1]) / 2)[first.columns]


def run(data, output) -> dict:
    started = time.monotonic()
    training = data.target.dropna().astype(int)
    splits = folds(training.index, training, data.rules, data.weekly)
    cutoffs = sorted({test[0][1] for _, test in splits})
    development = [s for s in splits if s[1][0][1] < cutoffs[-2]]
    holdout = [s for s in splits if s[1][0][1] >= cutoffs[-2]]
    print("Construyendo variables experimentales", flush=True)
    features = data.features.join(extra_features(data))
    saved = json.loads((output / "optimizacion.json").read_text("utf-8"))["studies"]
    reference_study = saved["catboost_pagos"]
    reference = candidate(
        "referencia", "catboost", reference_study["params"], reference_study["daily"]
    )
    gps_all = PAYMENT_FEATURES + GPS_FEATURES
    plans = {
        "referencia_operativa": (reference, PAYMENT_FEATURES),
        "trio_pagos": (BLEND, PAYMENT_FEATURES),
        "umbral_y_calendario": (BLEND, PAYMENT_FEATURES + THRESHOLD),
        "segmentos_como_variables": (BLEND, PAYMENT_FEATURES + SEGMENTS),
        "referencia_mas_umbral": (reference, PAYMENT_FEATURES + THRESHOLD),
        "modelos_por_segmento": (
            Candidate("especialistas", "Ensamble", Specialists, True),
            PAYMENT_FEATURES + THRESHOLD,
        ),
        "gps_anomalias": (BLEND, PAYMENT_FEATURES + ANOMALY),
        "gps_anomalias_interacciones": (BLEND, PAYMENT_FEATURES + ANOMALY + INTERACTIONS),
        "gps_completo": (BLEND, gps_all + ANOMALY + INTERACTIONS + THRESHOLD),
        "ranking_directo": (
            Candidate("rankers", "Ranking", Rankers, True),
            PAYMENT_FEATURES + THRESHOLD,
        ),
    }
    scores = {}

    def evaluate(name, model, columns, chosen):
        return out_of_time(model, features, training, chosen, columns, data.weekly)

    for name, (model, columns) in plans.items():
        scores[name] = evaluate(name, model, columns, development)
        got = score_metrics(scores[name], data.rules)
        print(
            f"  {name}: Recall@20% {got['recall_at_20']:.3f} · puntaje {merit(got):.4f} "
            f"({time.monotonic() - started:.0f} s)",
            flush=True,
        )
    for other in ("umbral_y_calendario", "ranking_directo", "gps_completo"):
        scores[f"mezcla_referencia_{other}"] = blend_ranks(
            scores["referencia_operativa"], scores[other]
        )

    base = scores["referencia_operativa"]
    base_merit = merit(score_metrics(base, data.rules))
    base_weeks = weekly_recall(base, data.rules)
    results = []
    for name, scored in scores.items():
        got = score_metrics(scored, data.rules)
        ranking_only = "ranking" in name or name.startswith("mezcla")
        if ranking_only:
            got["brier"] = None
            value = (got["recall_at_20"] + 0.5 * got["average_precision"]) - (
                score_metrics(base, data.rules)["brier"] * 0.5
            )
        else:
            value = merit(got)
        weeks = weekly_recall(scored, data.rules)
        wins = sum(weeks[c][0] >= base_weeks[c][0] - 1e-9 for c in weeks)
        interval = None
        if name != "referencia_operativa":
            interval = paired_bootstrap(base, scored, data.rules)
        accepted = bool(
            interval
            and value - base_merit >= MIN_GAIN
            and wins > len(weeks) / 2
            and interval["share_positive"] >= 0.8
        )
        results.append(
            {
                "name": name,
                "development": got,
                "score": value,
                "gain": value - base_merit,
                "weekly": [weeks[c][0] for c in sorted(weeks)],
                "weeks_not_worse": wins,
                "interval_vs_reference": interval,
                "accepted": accepted,
            }
        )

    accepted = sorted((r for r in results if r["accepted"]), key=lambda r: -r["score"])
    confirmation = None
    if accepted:
        name = accepted[0]["name"]
        parts = [name]
        if name.startswith("mezcla_referencia_"):
            parts = ["referencia_operativa", name.removeprefix("mezcla_referencia_")]
        after = [evaluate(p, *plans[p], holdout) for p in parts]
        final = after[0] if len(after) == 1 else blend_ranks(*after)
        before = evaluate("referencia_operativa", *plans["referencia_operativa"], holdout)
        confirmation = {
            "name": name,
            "test": score_metrics(final, data.rules),
            "reference_test": score_metrics(before, data.rules),
            "interval": paired_bootstrap(before, final, data.rules),
        }

    # ¿El GPS aporta en algún segmento definido de antemano? Solo desarrollo.
    segments = {}
    index = features.loc[base.set_index(["id_contrato", "fecha_corte"]).index]
    definitions = {
        "al día": index.dias_atraso_actual == 0,
        "atraso de 1 a 6 días": index.dias_atraso_actual > 0,
        "historial corto (menos de 5 cuotas)": index.cuotas_vencidas < 5,
        "historial de 5 o más cuotas": index.cuotas_vencidas >= 5,
        "cobertura GPS incompleta (28 d)": index.cobertura_28d < 0.999,
        "cobertura GPS completa (28 d)": index.cobertura_28d >= 0.999,
    }
    for label, mask in definitions.items():
        keys = index.index[mask.to_numpy()]
        row = {"rows": int(mask.sum())}
        for tag, name in (("pagos", "umbral_y_calendario"), ("pagos_gps", "gps_completo")):
            part = scores[name].set_index(["id_contrato", "fecha_corte"]).loc[keys].reset_index()
            row["positives"] = int(part.target.sum())
            both = part.target.nunique() == 2
            row[f"ap_{tag}"] = (
                float(average_precision_score(part.target, part.probability)) if both else None
            )
            row[f"recall_{tag}"] = recall_at_priority(part, data.rules) if both else None
        segments[label] = row

    coverage = data.features[
        data.features.index.get_level_values("fecha_corte").isin(data.weekly)
    ]
    quality = {
        "median_coverage_28d": float(coverage.cobertura_28d.median()),
        "share_rows_coverage_below_80": float((coverage.cobertura_28d < 0.8).mean()),
        "share_rows_silent_3d": float((coverage.dias_sin_reporte >= 3).mean()),
        "new_default_rate_silent_3d": float(
            training.reindex(coverage.index)[coverage.dias_sin_reporte >= 3].dropna().mean()
        ),
        "new_default_rate_all": float(training.reindex(coverage.index).dropna().mean()),
        "rows_silent_3d": int(
            training.reindex(coverage.index)[coverage.dias_sin_reporte >= 3].notna().sum()
        ),
    }
    report = {
        "generated": date.today().isoformat(),
        "rule": "ganancia >= 0,01; no peor en la mayoría de cortes; positiva en >= 80%",
        "development_cutoffs": [str(s[1][0][1].date()) for s in development],
        "positives_development": int(base.target.sum()),
        "results": results,
        "accepted": [r["name"] for r in accepted],
        "confirmation": confirmation,
        "gps_segments": segments,
        "gps_quality": quality,
        "seconds": round(time.monotonic() - started),
    }
    (output / "experimentos.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    return report


def tuned_round(data, output, report: dict, minutes: float = 10) -> dict:
    """Misma búsqueda de hiperparámetros para las variables nuevas, y estabilidad por semilla."""
    import optuna

    from ml.optimize import _stall, space

    optuna.logging.set_verbosity(optuna.logging.ERROR)
    started = time.monotonic()
    training = data.target.dropna().astype(int)
    splits = folds(training.index, training, data.rules, data.weekly)
    cutoffs = sorted({test[0][1] for _, test in splits})
    development = [s for s in splits if s[1][0][1] < cutoffs[-2]]
    features = data.features.join(extra_features(data))
    saved = json.loads((output / "optimizacion.json").read_text("utf-8"))["studies"]
    study_ = saved["catboost_pagos"]

    def scored(model, columns):
        return out_of_time(model, features, training, development, columns, data.weekly)

    base = scored(
        candidate("referencia", "catboost", study_["params"], study_["daily"]), PAYMENT_FEATURES
    )
    base_metrics = score_metrics(base, data.rules)
    seeds = [
        score_metrics(
            scored(
                candidate(
                    "semilla", "catboost", study_["params"] | {"random_strength": r}, True
                ),
                PAYMENT_FEATURES,
            ),
            data.rules,
        )["recall_at_20"]
        for r in (study_["params"]["random_strength"] * k for k in (0.5, 0.8, 1.25, 2.0))
    ]
    plans = {
        "umbral": PAYMENT_FEATURES + THRESHOLD,
        "gps_anomalias": PAYMENT_FEATURES + ANOMALY + INTERACTIONS,
    }
    pending = [(f, n) for f in ("catboost", "lightgbm", "xgboost") for n in plans]
    deadline = started + minutes * 60
    results = []
    for position, (family, name) in enumerate(pending):
        columns = plans[name]

        def objective(trial, family=family, columns=columns):
            params = space(family, trial)
            daily = trial.suggest_categorical("daily", [False, True])
            model = candidate("prueba", family, params, daily)
            trial.set_user_attr("params", params)
            return merit(score_metrics(scored(model, columns), data.rules))

        study = optuna.create_study(
            direction="maximize", sampler=optuna.samplers.TPESampler(seed=42)
        )
        budget = max(20.0, (deadline - time.monotonic()) / (len(pending) - position))
        study.optimize(objective, n_trials=60, timeout=budget, callbacks=[_stall(25)])
        best = study.best_trial
        result = scored(
            candidate(name, family, best.user_attrs["params"], best.params["daily"]), columns
        )
        got = score_metrics(result, data.rules)
        weeks, reference = weekly_recall(result, data.rules), weekly_recall(base, data.rules)
        wins = sum(weeks[c][0] >= reference[c][0] - 1e-9 for c in weeks)
        interval = paired_bootstrap(base, result, data.rules)
        gain = merit(got) - merit(base_metrics)
        results.append(
            {
                "name": f"optuna_{family}_{name}",
                "trials": len(study.trials),
                "development": got,
                "gain": gain,
                "weeks_not_worse": wins,
                "interval_vs_reference": interval,
                "accepted": bool(
                    gain >= MIN_GAIN
                    and wins > len(weeks) / 2
                    and interval["share_positive"] >= 0.8
                ),
            }
        )
        print(
            f"  {results[-1]['name']}: Recall@20% {got['recall_at_20']:.3f} ganancia {gain:+.4f} "
            f"{len(study.trials)} ensayos",
            flush=True,
        )
    report["tuned"] = {
        "results": results,
        "reference_recall": base_metrics["recall_at_20"],
        "reference_recall_other_settings": seeds,
        "seconds": round(time.monotonic() - started),
    }
    (output / "experimentos.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    return report


def main() -> None:
    from app.config import private_dir
    from ml.cli import aggregated_telemetry, settings, workbook_path
    from ml.data import load_installments
    from ml.pipeline import prepare_dataset

    config = settings()
    directory = private_dir()
    installments, codes = load_installments(workbook_path(config))
    data = prepare_dataset(
        installments,
        directory / "gps_cache",
        cutoff=config.millennium_cutoff_date,
        official=directory,
        allow_derived=True,
        telemetry=aggregated_telemetry(directory, sorted(codes)),
    )
    output = directory / "salidas"
    report = tuned_round(data, output, run(data, output))
    print("Estabilidad de la referencia:", report["tuned"]["reference_recall"],
          report["tuned"]["reference_recall_other_settings"])
    for row in sorted(report["results"], key=lambda r: -r["score"]):
        interval = row["interval_vs_reference"]
        print(
            f"{row['name']:45s} R20 {row['development']['recall_at_20']:.3f} "
            f"ganancia {row['gain']:+.4f} semanas {row['weeks_not_worse']}/3 "
            f"P(>0) {interval['share_positive'] if interval else float('nan'):.2f} "
            f"{'ACEPTADO' if row['accepted'] else ''}"
        )
    print("Confirmación:", json.dumps(report["confirmation"], indent=1))
    print("Segmentos:", json.dumps(report["gps_segments"], indent=1, ensure_ascii=False))
    print("Calidad GPS:", report["gps_quality"], f"| {report['seconds']} s")


__all__ = ["build", "extra_features", "run"]

if __name__ == "__main__":
    main()
