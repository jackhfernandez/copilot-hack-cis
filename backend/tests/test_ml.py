from datetime import timedelta

import pandas as pd
import pytest

from ml.evaluate import official_holdout, recall_at_priority, temporal_splits
from ml.features import GPS_FEATURES, PAYMENT_FEATURES, TRACKER_FEATURES, build_features
from ml.predict import evaluation_csv, explain_advanced, predict_advanced
from ml.preprocessing import SNAPSHOT_KEY, BusinessRules, build_target
from ml.train import fit_pair, validate_and_train


def test_features_strictly_before_cutoff_and_due_with_explicit_missing_gps():
    snapshots = pd.DataFrame(
        [
            ["A", "2026-01-20", "2026-01-19", "Auto", "T1"],
            ["B", "2026-01-20", "2026-01-21", "Flota", "T2"],
        ],
        columns=[*SNAPSHOT_KEY, "fecha_vencimiento", "producto", "modelo_rastreador"],
    )
    payments = pd.DataFrame(
        [
            [1, "A", "2026-01-18", "2026-01-16"],
            [1, "A", "2026-01-18", "2026-01-16"],
            [2, "A", "2026-01-19", "2026-01-14"],
            [3, "B", "2026-01-20", "2026-01-14"],
        ],
        columns=["id_pago", "id_contrato", "fecha_pago", "fecha_vencimiento"],
    )
    trips = pd.DataFrame(
        [
            [1, "A", "2026-01-17", "2026-01-18", 3],
            [2, "A", "2026-01-18", "2026-01-19", 12],
        ],
        columns=["id_viaje", "id_contrato", "fecha_inicio", "fecha_fin", "distance"],
    )
    points = pd.DataFrame(
        [
            [1, "A", "2026-01-18", 1200],
            [2, "A", "2026-01-19", 9000],
        ],
        columns=["id_punto", "id_contrato", "fecha_gps", "io16"],
    )

    features = build_features(snapshots, payments, BusinessRules(), trips=trips, gps_points=points)
    a, b = features.iloc[0], features.iloc[1]
    assert a.pagos_observados == 1
    assert b.pagos_observados == 0
    assert a.atraso_promedio == 2
    assert a.distancia_viajes_km == 3
    assert a.distancia_io16_km == 1.2
    assert a.dias_con_senal == 1
    assert b.cobertura_gps == 0
    assert pd.isna(b.distancia_io16_km)
    assert list(build_features(snapshots, payments, BusinessRules()).columns) == PAYMENT_FEATURES


def test_target_excludes_existing_delinquency_and_unknown_negatives():
    cut = "2026-01-05"
    snapshots = pd.DataFrame([(contract, cut) for contract in "ABCD"], columns=SNAPSHOT_KEY)
    states = pd.DataFrame(
        [
            ["A", cut, 1],
            ["A", "2026-01-19", 7],
            ["B", cut, 0],
            ["B", "2026-01-12", 2],
            ["B", "2026-01-19", 1],
            ["C", cut, 7],
            ["C", "2026-01-12", 9],
            ["D", cut, 1],
            ["D", "2026-01-26", 8],
        ],
        columns=["id_contrato", "fecha_estado", "dias_atraso"],
    )
    labels = build_target(snapshots, states, BusinessRules())
    assert labels.iloc[:2].tolist() == [1, 0]
    assert labels.iloc[2:].isna().all()


def test_temporal_purge_and_ranking():
    cuts = pd.date_range("2026-01-05", periods=14, freq="7D", tz="UTC")
    index = pd.MultiIndex.from_arrays([["A"] * len(cuts), cuts], names=SNAPSHOT_KEY)
    rules = BusinessRules()
    dev, official = official_holdout(index, rules)
    assert len(official) == 6
    assert len(dev) == 6
    for train, validation in temporal_splits(dev, rules):
        assert train[-1][1] + timedelta(days=14) < validation[0][1]
    scored = pd.DataFrame(
        [
            ["A", cuts[0], 0.9, 1],
            ["B", cuts[0], 0.1, 1],
            ["A", cuts[1], 0.3, 1],
            ["B", cuts[1], 0.2, 0],
        ],
        columns=[*SNAPSHOT_KEY, "probability", "target"],
    )
    assert recall_at_priority(scored, rules) == 2 / 3


def test_csv_preserves_every_evaluation_row_and_fails_on_missing_predictions():
    date = "2026-01-05"
    evaluation = pd.DataFrame([["B", date], ["A", date], ["A", date]], columns=SNAPSHOT_KEY)
    index = pd.MultiIndex.from_arrays([["A", "B"], pd.to_datetime([date] * 2, utc=True)])
    predictions = pd.Series([0.25, 0.9], index=index)
    assert evaluation_csv(evaluation, predictions, "probabilidad").splitlines() == [
        "id_contrato,fecha_corte,probabilidad",
        "B,2026-01-05,0.9",
        "A,2026-01-05,0.25",
        "A,2026-01-05,0.25",
    ]
    with pytest.raises(ValueError, match="Cada fila"):
        evaluation_csv(evaluation, predictions.iloc[:1])


def test_reference_models_train_and_score_without_using_official_cuts(tmp_path):
    dates = pd.date_range("2026-01-05", periods=13, freq="7D", tz="UTC")
    index = pd.MultiIndex.from_product([list("01234"), dates], names=SNAPSHOT_KEY)
    records = []
    for contract, cutoff in index:
        delay = int(contract)
        days = cutoff.day % 28
        records.append(
            [3, delay, delay / 10, days, days / 28, days * 2, days * 3, "Auto", f"T{delay % 2}"]
        )
    features = pd.DataFrame(
        records,
        index=index,
        columns=PAYMENT_FEATURES + GPS_FEATURES + TRACKER_FEATURES,
    )
    target = features.atraso_promedio.ge(3).astype(int).rename("target")
    artifact = tmp_path / "reference.joblib"
    rules = BusinessRules()
    metrics = validate_and_train(features, target, rules, artifact)
    _, official = official_holdout(index, rules)
    assert len(metrics) > 1
    assert all(row["fecha_corte"] < dates[-6] for row in metrics[1:])
    assert predict_advanced(artifact, features.loc[official]).between(0, 1).all()

    models = fit_pair(features.drop(official), target)
    explanation = explain_advanced(models["advanced"], features.iloc[:1])
    assert explanation.shape == (1, len(features.columns))
