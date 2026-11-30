"""Nuevas predicciones: paridad con el entrenamiento, validación y aislamiento."""

import json
import shutil
from base64 import b64encode
from datetime import date

import joblib
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app
from ml import inference
from ml.features import PAYMENT_FEATURES
from ml.gps import load_cache
from ml.models import build
from ml.policy import load_policy
from ml.synthetic import DEMO_CUTOFF

client = TestClient(app)
TODAY = date(2026, 11, 30)


@pytest.fixture
def results(demo_run, tmp_path):
    directory = tmp_path / "results"
    shutil.copytree(demo_run[0], directory, ignore=shutil.ignore_patterns("gps", "lotes"))
    settings = Settings(_env_file=None, millennium_artifacts_dir=str(directory))
    app.dependency_overrides[get_settings] = lambda: settings
    yield directory
    app.dependency_overrides.clear()


def payments_only(directory):
    """Variante del paquete con un modelo que solo usa pagos (como el operativo real)."""
    bundle = joblib.load(directory / "modelo.joblib")
    sample = bundle["background"].reindex(columns=PAYMENT_FEATURES)
    target = (sample.dias_atraso_actual > 0).astype(int)
    model = build("logistica", {"C": 0.5}).fit(sample, target)
    bundle |= {"model": model, "columns": PAYMENT_FEATURES, "background": sample,
               "alternatives": [("logistica", model)]}
    joblib.dump(bundle, directory / "modelo.joblib")
    return bundle


def rows(*items):
    return pd.DataFrame(items, columns=list(inference.PAYMENT_TEMPLATE))


def upload(name: str, text: str) -> dict:
    return {"name": name, "content_base64": b64encode(text.encode("utf-8")).decode()}


def example(kind: str) -> str:
    response = client.get(f"/api/predict/template/{kind}?ejemplo=true")
    assert response.status_code == 200
    return response.content.decode("utf-8-sig")


def test_inference_reproduces_the_training_scores(demo_run):
    output, source, _ = demo_run
    bundle = inference.load_bundle(output)
    telemetry = load_cache(
        output / "gps", sorted(source.id_contrato.unique()), load_policy()["gps"]
    )
    result = inference.predict(bundle, source, DEMO_CUTOFF, telemetry, today=TODAY)
    stored = json.loads((output / "scoring.json").read_text("utf-8"))["contracts"]
    expected = {item["id_contrato"]: item for item in stored}
    assert len(result["records"]) > 100
    for item in result["records"]:
        reference = expected[item["id_contrato"]]
        assert item["probability"] == pytest.approx(reference["probability"], abs=1e-6)
        assert item["features"] == reference["features"]
        assert item["days_overdue"] == reference["days_overdue"]


def test_insufficient_history_gets_no_probability(demo_run):
    bundle = inference.load_bundle(demo_run[0])
    frame, _ = inference.parse_installments(
        rows(["NUEVO-1", 1, "2026-10-26", "", "", "no"], ["VIEJO-1", 1, "2026-09-07",
             "2026-09-07", "2026-09-07", "no"], ["VIEJO-1", 2, "2026-09-14", "2026-09-14",
             "2026-09-14", "no"])
    )
    result = inference.predict(bundle, frame, DEMO_CUTOFF, today=TODAY)
    reasons = {item["id_contrato"]: " ".join(item["reasons"]) for item in result["insufficient"]}
    assert "al menos 2" in reasons["NUEVO-1"]
    assert "VIEJO-1" in reasons
    assert result["records"] == []


@pytest.mark.parametrize(
    ("row", "message"),
    [
        (["A-1", 1, "31-31-2026", "", "", "no"], "fecha no reconocida"),
        (["=cmd", 1, "2026-09-07", "", "", "no"], "identificador"),
        (["A-1", 1.5, "2026-09-07", "", "", "no"], "entero"),
        (["A-1", 1, "2026-09-07", "2026-09-09", "2026-09-08", "no"], "posterior"),
        (["A-1", 1, "2026-09-07", "", "2026-09-08", "si"], "refinanciada"),
        (["A-1", 1, "", "", "", "no"], "vencimiento"),
    ],
)
def test_invalid_installments_are_explained(row, message):
    with pytest.raises(inference.InputError) as error:
        inference.parse_installments(rows(row))
    assert message in " ".join(error.value.problems)


def test_conflicting_duplicates_and_missing_columns_are_rejected():
    first = ["A-1", 1, "2026-09-07", "", "", "no"]
    second = ["A-1", 1, "2026-09-08", "", "", "no"]
    with pytest.raises(inference.InputError, match="datos distintos"):
        inference.parse_installments(rows(first, second))
    with pytest.raises(inference.InputError, match="Faltan columnas"):
        inference.parse_installments(pd.DataFrame({"id_contrato": ["A"]}))
    with pytest.raises(inference.InputError, match="csv o .xlsx"):
        inference.read_table("datos.exe", b"x")
    with pytest.raises(inference.InputError):
        inference.read_table("datos.xlsx", b"no es un excel")


def test_silent_gps_days_cannot_carry_values():
    frame = pd.DataFrame(
        [["A-1", "2026-10-01", "sin señal", "0", "", "", "", ""]], columns=inference.GPS_TEMPLATE
    )
    with pytest.raises(inference.InputError, match="sin señal"):
        inference.parse_gps(frame)


def test_model_with_gps_refuses_contracts_without_telemetry(demo_run):
    bundle = inference.load_bundle(demo_run[0])
    if not any(c in inference.GPS_FEATURES for c in bundle["columns"]):
        pytest.skip("El modelo de la demo no usa GPS.")
    frame, _ = inference.parse_installments(
        rows(["A-1", 1, "2026-10-19", "", "", "no"], ["A-1", 2, "2026-10-26", "", "", "no"])
    )
    result = inference.predict(bundle, frame, DEMO_CUTOFF, today=TODAY)
    assert not result["records"] and "GPS" in result["insufficient"][0]["reasons"][0]


def test_future_payments_are_ignored_and_cutoff_is_validated(results):
    bundle = payments_only(results)
    base = [["A-1", n, f"2026-10-{d:02d}", "", "", "no"] for n, d in ((1, 12), (2, 19))]
    paid_later = [[*r[:3], "2026-11-05", "2026-11-05", "no"] for r in base]
    scores = []
    for data in (base, paid_later):
        frame, _ = inference.parse_installments(rows(*data))
        result = inference.predict(bundle, frame, DEMO_CUTOFF, today=TODAY)
        scores.append(result["records"][0]["probability"])
    assert scores[0] == scores[1]
    assert any("aún no ocurren" in warning for warning in result["warnings"])
    with pytest.raises(inference.InputError, match="fecha de corte"):
        inference.predict(bundle, frame, date(2027, 6, 1), today=TODAY)


def test_batch_upload_activation_and_isolation(results):
    original = (results / "predicciones.csv").read_bytes()
    info = client.get("/api/predict/info").json()
    assert info["ready"] and info["active_batch"] is None
    body = {
        "cutoff": "2026-11-01",
        "cuotas": upload("cuotas.csv", example("cuotas")),
        "gps": upload("gps.csv", example("gps")),
    }
    preview = client.post("/api/predict/batch", json=body)
    assert preview.status_code == 200, preview.text
    preview = preview.json()
    assert preview["contracts"] == 2 and preview["items"]
    # Una vista previa no cambia la cartera.
    assert client.get("/api/portfolio").json()["total"] == 160
    exported = client.get(f"/api/predict/batch/{preview['id']}/export").text
    assert "EJEMPLO-001" in exported
    assert client.post(f"/api/predict/batch/{preview['id']}/activate").status_code == 200
    assert client.get("/api/portfolio").json()["total"] == len(preview["items"])
    contract = preview["items"][0]["id_contrato"]
    reply = client.post(
        "/api/agent/chat", json={"question": "Analiza este contrato", "id_contrato": contract}
    )
    assert reply.status_code == 200 and contract in reply.json()["answer"]
    review = {"decision": "aprobada", "note": ""}
    assert client.post(f"/api/contracts/{contract}/review", json=review).status_code == 200
    assert not (results / "revisiones.json").exists()
    assert client.get("/api/predictions/export").content == original
    assert client.post("/api/predict/reset").json()["active_batch"] is None
    assert client.get("/api/portfolio").json()["total"] == 160


def test_single_prediction_and_errors(results):
    payments_only(results)
    cuotas = [
        {"numero_cuota": n, "fecha_vencimiento": f"2026-10-{d:02d}"}
        for n, d in ((1, 12), (2, 19), (3, 26))
    ]
    body = {"cutoff": "2026-11-01", "id_contrato": "NUEVO-7", "cuotas": cuotas}
    result = client.post("/api/predict/single", json=body).json()
    assert result["id"] is None and result["in_default"] == 1
    assert result["items"][0]["action"]["requires_human_review"]
    bad = client.post("/api/predict/single", json={**body, "cutoff": "2030-01-01"})
    assert bad.status_code == 422 and "corte" in bad.json()["detail"]
    broken = {"cutoff": "2026-11-01", "cuotas": {"name": "a.csv", "content_base64": "%%%"}}
    assert client.post("/api/predict/batch", json=broken).status_code == 422
    for path in ("..%2f..%2fx", "20260101-000000-zzzzzz"):
        assert client.get(f"/api/predict/batch/{path}/export").status_code == 404
