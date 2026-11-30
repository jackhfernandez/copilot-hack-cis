"""Fuga temporal, entrega según plantilla, recuperación de respaldos y consultas del agente."""

import zipfile

import numpy as np
import pandas as pd
import pytest

from app.agent.planner import answer
from app.agent.tools import Session
from app.services.portfolio import from_artifacts
from ml.data import clean_installments
from ml.evaluate import temporal_splits
from ml.features import build_features
from ml.policy import load_policy
from ml.preprocessing import SNAPSHOT_KEY, BusinessRules, build_target
from ml.restore import restore
from ml.submission import check_submission, read_template, submission_text, write_submission

RULES = BusinessRules()
MAPPING = load_policy()["tablas_oficiales"]["plantilla"]


def installments(rows):
    columns = ["id_contrato", "cuota", "vencimiento", "completada", "refinanciada", "primer_pago"]
    return clean_installments(pd.DataFrame(rows, columns=columns))


def features_at(frame, day):
    snapshot = pd.DataFrame({"id_contrato": ["T-1"], "fecha_corte": [pd.Timestamp(day)]})
    activity = pd.DataFrame(
        columns=["id_contrato", "fecha", "km", "horas_activas", "movimiento", "km_noche"]
    )
    queried = pd.DataFrame(columns=["id_contrato", "fecha"])
    for item in (activity, queried):
        item["fecha"] = pd.to_datetime(item.fecha)
    return build_features(snapshot, frame, activity, queried, RULES).iloc[0]


def test_refinancing_is_unknown_until_the_next_installment_is_paid():
    frame = installments(
        [
            ("T-1", 1, "2026-09-07", None, True, None),
            ("T-1", 2, "2026-09-14", "2026-09-30", False, "2026-09-30"),
        ]
    )
    before = features_at(frame, "2026-09-20")
    after = features_at(frame, "2026-10-04")
    # El 20 de septiembre nadie podía saber que la primera cuota se refinanciaría.
    assert before.dias_atraso_actual == 13
    assert before.cuotas_abiertas == 2
    assert after.cuotas_abiertas == 0


def test_payment_features_only_use_events_before_the_cutoff():
    past = [("T-1", 1, "2026-09-07", "2026-09-07", False, "2026-09-07")]
    future = [("T-1", 2, "2026-09-14", "2026-09-25", False, "2026-09-22")]
    unknown = [("T-1", 2, "2026-09-14", None, False, None)]
    first = features_at(installments(past + future), "2026-09-21")
    second = features_at(installments(past + unknown), "2026-09-21")
    pd.testing.assert_series_equal(first, second)
    prepaid = past + [("T-1", 2, "2026-09-28", "2026-09-18", False, "2026-09-18")]
    assert features_at(installments(prepaid), "2026-09-21").pagos_adelantados == 1


def test_training_horizons_have_closed_at_the_evaluated_cutoff():
    cutoffs = pd.date_range("2026-09-06", periods=7, freq="7D")
    index = pd.MultiIndex.from_product([["T-1", "T-2"], cutoffs], names=SNAPSHOT_KEY)
    for train, test in temporal_splits(index, RULES):
        evaluated = test.get_level_values("fecha_corte")[0]
        horizon_end = train.get_level_values("fecha_corte") + pd.Timedelta(days=14)
        assert horizon_end.max() <= evaluated


def test_states_between_weekly_measurements_do_not_change_the_label():
    days = ["2026-09-06", "2026-09-10", "2026-09-13", "2026-09-20"]
    states = pd.DataFrame(
        {"id_contrato": "T-1", "fecha_estado": days, "dias_atraso": [0, 9, 0, 2]}
    )
    snapshot = pd.DataFrame({"id_contrato": ["T-1"], "fecha_corte": ["2026-09-06"]})
    assert build_target(snapshot, states, RULES).tolist() == [0]


@pytest.fixture
def template(tmp_path):
    path = tmp_path / "plantilla_predicciones.csv"
    path.write_bytes(
        b"\xef\xbb\xbfcodigo_cliente,fecha_corte,probabilidad\r\n"
        b"T-2,2026-11-01,\r\nT-1,2026-11-01,\r\n"
    )
    return path


def test_submission_preserves_template_columns_order_and_format(template, tmp_path):
    raw, keys = read_template(template, MAPPING)
    assert list(keys.id_contrato) == ["T-2", "T-1"]
    output = tmp_path / "entrega.csv"
    write_submission(template, output, submission_text(raw, np.array([0.5, 0]), "probabilidad"))
    content = output.read_bytes()
    assert content.startswith(b"\xef\xbb\xbfcodigo_cliente,fecha_corte,probabilidad\r\nT-2,")
    assert check_submission(template, output, MAPPING) == []


@pytest.mark.parametrize("values", [[0.5, np.nan], [0.5, 1.2], [0.5]])
def test_submission_rejects_invalid_probabilities(template, values):
    raw, _ = read_template(template, MAPPING)
    with pytest.raises(ValueError):
        submission_text(raw, np.array(values), "probabilidad")


def test_check_detects_reordered_rows(template, tmp_path):
    bad = tmp_path / "mal.csv"
    bad.write_text(
        "codigo_cliente,fecha_corte,probabilidad\nT-1,2026-11-01,0.2\nT-2,2026-11-01,0.1\n",
        encoding="utf-8",
    )
    assert check_submission(template, bad, MAPPING)


def test_restore_never_overwrites(tmp_path):
    with zipfile.ZipFile(tmp_path / "respaldo_gps.zip", "w") as archive:
        archive.writestr("agregados_gps/a.json.gz", b"nuevo")
        archive.writestr("agregados_gps/b.json.gz", b"nuevo")
    (tmp_path / "agregados_gps").mkdir()
    (tmp_path / "agregados_gps" / "a.json.gz").write_bytes(b"original")
    summary = restore(tmp_path)
    assert summary["respaldo_gps.zip"] == {"added": 1, "kept": 1}
    assert (tmp_path / "agregados_gps" / "a.json.gz").read_bytes() == b"original"


def test_restore_rejects_paths_outside_the_folder(tmp_path):
    with zipfile.ZipFile(tmp_path / "respaldo_gps.zip", "w") as archive:
        archive.writestr("../fuera.txt", b"x")
    with pytest.raises(ValueError):
        restore(tmp_path)


@pytest.mark.parametrize(
    ("question", "tool"),
    [
        ("¿Qué contratos debemos revisar hoy?", "listar_prioridades"),
        ("¿Cómo cambia el riesgo de la cartera?", "tendencia_cartera"),
        ("¿Qué resultado tendría priorizar el 20% de mayor riesgo?", "resultado_priorizacion"),
        ("¿Cuáles son las limitaciones de esta predicción?", "limitaciones_prediccion"),
    ],
)
def test_agent_answers_portfolio_questions_with_the_right_tool(demo_run, question, tool):
    session = Session(from_artifacts(demo_run[0]))
    assert answer(session, question, None)
    assert tool in [step.tool for step in session.steps]


@pytest.mark.parametrize(
    ("question", "tool"),
    [
        ("¿Por qué este contrato presenta riesgo?", "explicar_riesgo"),
        ("¿Qué acciones preventivas recomienda?", "accion_recomendada"),
        ("¿Qué señales GPS respaldan la alerta?", "actividad_gps"),
        ("¿Cuáles son las limitaciones de esta predicción?", "limitaciones_prediccion"),
    ],
)
def test_agent_answers_contract_questions(demo_run, question, tool):
    data = from_artifacts(demo_run[0])
    session = Session(data)
    assert answer(session, question, data.contracts[0].id_contrato)
    assert tool in [step.tool for step in session.steps]


def test_report_has_scientific_evidence(demo_run):
    metrics = demo_run[2]
    assert metrics["operative"]["all"]["positives"] > 0
    assert metrics["capacity"] and metrics["ablation"] and metrics["trend"]
    assert "gps_only" in metrics["diagnostics"]
    assert (demo_run[0] / "reportes" / "ranking_top20.csv").is_file()
