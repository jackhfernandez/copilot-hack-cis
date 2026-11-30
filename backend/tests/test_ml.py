import csv
import json
from datetime import date, timedelta
from io import StringIO

import numpy as np
import pandas as pd
import pytest

from ml.data import clean_installments, derive_weekly_states
from ml.evaluate import official_holdout, recall_at_priority, temporal_splits
from ml.features import GPS_FEATURES, build_features
from ml.gps import daily_activity
from ml.pipeline import MissingLabels, run_pipeline
from ml.policy import load_policy, recommend
from ml.predict import contributions, evaluation_csv
from ml.preprocessing import SNAPSHOT_KEY, BusinessRules, build_target
from ml.synthetic import DEMO_CUTOFF
from ml.train import CANDIDATES, FEATURE_SETS, fit

RULES = BusinessRules()
GPS_RULES = load_policy()["gps"]


def installments(rows):
    frame = pd.DataFrame(
        rows, columns=["id_contrato", "cuota", "vencimiento", "completada", "refinanciada"]
    )
    return clean_installments(frame)


def activity(rows):
    columns = ["id_contrato", "fecha", "puntos", "km", "horas_activas", "km_noche"]
    columns += ["excesos", "bruscos", "movimiento"]
    return pd.DataFrame(
        [(c, pd.Timestamp(d), 10, km, 5, 0, 0, 0, True) for c, d, km in rows], columns=columns
    )


def test_features_ignore_everything_from_the_cutoff_onwards():
    snapshots = pd.DataFrame([("A", "2026-10-04")], columns=SNAPSHOT_KEY)
    past = [("A", 1, "2026-09-20", "2026-09-22", False), ("A", 2, "2026-09-27", None, False)]
    queried = pd.DataFrame({"id_contrato": "A", "fecha": pd.date_range("2026-09-06", "2026-10-03")})
    base = build_features(
        snapshots, installments(past), activity([("A", "2026-10-03", 80)]), queried, RULES
    )
    # Pago posterior, cuota que vence en el corte y GPS posterior no cambian nada.
    future = [
        ("A", 1, "2026-09-20", "2026-09-22", False),
        ("A", 2, "2026-09-27", "2026-10-05", False),
        ("A", 3, "2026-10-04", "2026-10-04", False),
    ]
    later = build_features(
        snapshots,
        installments(future),
        activity([("A", "2026-10-03", 80), ("A", "2026-10-04", 999)]),
        pd.concat(
            [queried, pd.DataFrame({"id_contrato": "A", "fecha": [pd.Timestamp("2026-10-04")]})]
        ),
        RULES,
    )
    pd.testing.assert_frame_equal(base, later)
    row = base.iloc[0]
    assert row.dias_atraso_actual == 7
    assert row.cuotas_abiertas == 1
    assert row.km_dia_28d == 80


def test_missing_signal_is_not_zero_activity():
    snapshots = pd.DataFrame(
        [("silent", "2026-10-04"), ("unqueried", "2026-10-04")], columns=SNAPSHOT_KEY
    )
    queried = pd.DataFrame(
        {"id_contrato": "silent", "fecha": pd.date_range("2026-09-06", "2026-10-03")}
    )
    features = build_features(
        snapshots,
        installments([("silent", 1, "2026-09-20", None, False)]),
        activity([]),
        queried,
        RULES,
    )
    silent, unqueried = features.iloc[0], features.iloc[1]
    assert silent.cobertura_28d == 0
    assert pd.isna(silent.km_dia_28d) and pd.isna(silent.dias_con_movimiento_7d)
    assert unqueried[GPS_FEATURES].isna().all()


def test_daily_activity_deduplicates_and_handles_units_and_gaps():
    points = pd.DataFrame(
        [
            ["2026-10-01 23:00:00", 40, True, 100.0, 0],
            ["2026-10-01 23:00:00", 40, True, 100.0, 0],
            ["2026-10-01 23:04:00", 100, True, 108.0, 1],
            ["2026-10-03 10:00:00", 60, True, None, 0],
            ["2026-10-03 10:01:00", 60, True, None, 0],
            ["2026-10-03 18:00:00", 60, True, None, 0],
        ],
        columns=["t", "speed", "moving", "odometer", "harsh"],
    )
    events = pd.DataFrame(columns=["id", "type", "message", "time"])
    days = daily_activity(points, events, GPS_RULES).set_index("fecha")
    assert list(days.index.day) == [1, 3]  # el día 2 sin reportes no existe
    first, third = days.iloc[0], days.iloc[1]
    assert first.puntos == 2 and first.km == 8 and first.km_noche == pytest.approx(8)
    assert first.excesos == 1 and first.bruscos == 1
    assert third.km == pytest.approx(1.0)  # 60 km/h durante 1 minuto; el hueco largo no suma


def test_derived_states_and_target():
    frame = installments(
        [
            ("A", 1, "2026-09-06", "2026-09-06", False),
            ("A", 2, "2026-09-13", None, False),
            ("B", 1, "2026-09-06", "2026-09-08", False),
            ("B", 2, "2026-09-13", "2026-09-13", False),
            ("C", 1, "2026-09-06", None, True),
        ]
    )
    days = [date(2026, 9, 13) + timedelta(days=7 * i) for i in range(3)]
    states = derive_weekly_states(frame, days)
    snapshots = pd.DataFrame([(c, "2026-09-13") for c in "ABC"], columns=SNAPSHOT_KEY)
    labels = build_target(snapshots, states, RULES)
    assert labels.tolist() == [1, 0, 0]


def test_temporal_purge_and_ranking():
    cuts = pd.date_range("2026-01-05", periods=14, freq="7D", tz="UTC")
    index = pd.MultiIndex.from_arrays([["A"] * len(cuts), cuts], names=SNAPSHOT_KEY)
    dev, official = official_holdout(index, RULES)
    assert len(official) == 6 and len(dev) == 6
    for train, validation in temporal_splits(dev, RULES):
        assert train[-1][1] + timedelta(days=14) <= validation[0][1]
    scored = pd.DataFrame(
        [
            ["A", cuts[0], 0.9, 1],
            ["B", cuts[0], 0.1, 1],
            ["A", cuts[1], 0.3, 1],
            ["B", cuts[1], 0.2, 0],
        ],
        columns=[*SNAPSHOT_KEY, "probability", "target"],
    )
    assert recall_at_priority(scored, RULES) == 2 / 3


def test_csv_preserves_every_evaluation_row_and_fails_on_missing_predictions():
    day = "2026-01-05"
    evaluation = pd.DataFrame([["B", day], ["A", day], ["A", day]], columns=SNAPSHOT_KEY)
    index = pd.MultiIndex.from_arrays([["A", "B"], pd.to_datetime([day] * 2, utc=True)])
    predictions = pd.Series([0.25, 0.9], index=index)
    assert evaluation_csv(evaluation, predictions, "probabilidad").splitlines() == [
        "id_contrato,fecha_corte,probabilidad",
        "B,2026-01-05,0.9",
        "A,2026-01-05,0.25",
        "A,2026-01-05,0.25",
    ]
    with pytest.raises(ValueError, match="Cada fila"):
        evaluation_csv(evaluation, predictions.iloc[:1])


def test_pipeline_outputs_are_consistent(demo_run):
    output, source, metrics = demo_run
    contracts = source.id_contrato.nunique()
    rows = list(csv.DictReader(StringIO((output / "predicciones.csv").read_text("utf-8"))))
    assert len(rows) == contracts
    assert all(0 <= float(row["prob_atraso"]) <= 1 for row in rows)
    scoring = json.loads((output / "scoring.json").read_text("utf-8"))
    eligible = [item for item in scoring["contracts"] if item["days_overdue"] < 7]
    assert sum(item["prioritized"] for item in eligible) == int(np.ceil(len(eligible) * 0.2))
    assert all(item["action"]["requires_human_review"] for item in scoring["contracts"])
    assert metrics["label_source"] == "derivada"
    assert metrics["evaluation_source"] == "provisional"
    comparison = metrics["gps_comparison"]
    assert comparison["pagos"]["test"]["rows"] == comparison["pagos_gps"]["test"]["rows"]
    assert max(metrics["development_cutoffs"]) < min(metrics["test_cutoffs"])


def test_missing_official_labels_block_unless_explicitly_derived(demo_run, tmp_path):
    output, source, _ = demo_run
    with pytest.raises(MissingLabels, match="estados_semanales"):
        run_pipeline(
            source,
            output / "gps",
            tmp_path,
            cutoff=DEMO_CUTOFF,
            source="real",
            log=lambda _: None,
        )
    assert not list(tmp_path.iterdir())


def test_every_model_family_explains_its_predictions():
    random = np.random.default_rng(1)
    columns = FEATURE_SETS["pagos_gps"]
    index = pd.MultiIndex.from_product(
        [range(120), [pd.Timestamp("2026-09-06")]], names=SNAPSHOT_KEY
    )
    features = pd.DataFrame(random.random((120, len(columns))), index=index, columns=columns)
    features.iloc[::7, -3:] = np.nan
    target = pd.Series((features.dias_atraso_actual > 0.7).astype(int), index=index)
    for candidate in CANDIDATES[::2]:
        model = fit(candidate, features, target, columns)
        effects = contributions(model, features.head(5), features)
        assert effects.shape == (5, len(columns))
        assert effects.abs().mean().idxmax() == "dias_atraso_actual", candidate.name


def test_actions_follow_policy_and_never_auto_execute():
    base = {"drivers": ["pagos"], "gps_state": "observada", "rules": RULES}
    assert recommend(prioritized=True, days_overdue=9, **base)["code"] == "mora_vigente"
    assert recommend(prioritized=True, days_overdue=3, **base)["code"] == "alerta_con_atraso"
    silent = recommend(
        prioritized=False, days_overdue=0, drivers=[], gps_state="sin reportes", rules=RULES
    )
    assert silent["code"] == "verificar_gps" and silent["requires_human_review"]


def test_official_evaluation_purges_overlapping_labels(demo_run, tmp_path):
    output, source, _ = demo_run
    official = tmp_path / "official"
    official.mkdir()
    ids = sorted(source.id_contrato.unique())[:5]
    pd.DataFrame({"id_contrato": ids, "fecha_corte": "2026-10-25"}).to_csv(
        official / "evaluacion.csv", index=False
    )
    metrics = run_pipeline(
        source,
        output / "gps",
        tmp_path / "out",
        cutoff=DEMO_CUTOFF,
        source="simulado",
        official=official,
        allow_derived=True,
        candidates=CANDIDATES[:1],
        log=lambda _: None,
    )
    assert metrics["evaluation_source"] == "oficial"
    # Etiquetas de 14 días que terminan antes del 25 de octubre.
    assert max(metrics["test_cutoffs"]) < "2026-10-11"
    assert len((tmp_path / "out" / "predicciones.csv").read_text("utf-8").splitlines()) == 6
