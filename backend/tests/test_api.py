import csv
from io import StringIO

from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app

client = TestClient(app)


def test_demo_workflow():
    assert client.get("/api/health").json()["status"] == "ok"
    queue = client.get("/api/contracts").json()
    assert queue["source"] == "simulado"
    assert queue["total"] == 20
    assert queue["priority_count"] == 4
    items = queue["items"]
    assert all("evidence" not in item for item in items)
    probabilities = [item["probability"] for item in items]
    assert sorted(probabilities, reverse=True) == probabilities
    assert client.get("/api/alerts").json() == items[:4]

    contract_id = items[0]["id_contrato"]
    detail = client.get(f"/api/contracts/{contract_id}").json()
    assert detail["prioritized"]
    assert detail["gps"]["status"] == detail["gps_status"]
    assert client.get("/api/contracts/desconocido").status_code == 404

    response = client.post(
        "/api/copilot/chat",
        json={"id_contrato": contract_id, "question": "¿Existe suficiente información GPS?"},
    )
    chat = response.json()
    assert response.status_code == 200
    assert chat["human_review_required"]
    assert chat["evidence"][0]["source"] == "GPS"
    assert f"{detail['probability']:.2%}".replace(".", ",") in chat["risk_summary"]
    assert (
        client.post(
            "/api/copilot/chat", json={"id_contrato": contract_id, "question": "  "}
        ).status_code
        == 422
    )

    assert client.get("/api/models/metrics").json()["status"] == "demostracion"
    export = client.get("/api/predictions/export")
    assert export.headers["x-data-source"] == "simulado"
    assert "predicciones-simuladas.csv" in export.headers["content-disposition"]
    rows = list(csv.DictReader(StringIO(export.text)))
    assert len(rows) == queue["total"]
    assert {row["id_contrato"]: float(row["prob_atraso"]) for row in rows} == {
        item["id_contrato"]: item["probability"] for item in items
    }


def test_unimplemented_providers_are_explicit():
    try:
        app.dependency_overrides[get_settings] = lambda: Settings(millennium_api_mode="http")
        assert client.get("/api/contracts").status_code == 503
        app.dependency_overrides[get_settings] = lambda: Settings(ai_provider="otro")
        assert (
            client.post(
                "/api/copilot/chat", json={"id_contrato": "MLN-1041", "question": "¿Por qué?"}
            ).status_code
            == 503
        )
    finally:
        app.dependency_overrides.pop(get_settings, None)
