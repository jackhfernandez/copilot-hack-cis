import csv
from datetime import date
from io import StringIO

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings, get_settings
from app.main import app
from app.routes.api import get_provider
from app.services.millennium import HttpMillennium
from app.services.tracker import TrackerClient

client = TestClient(app)


@pytest.fixture(autouse=True)
def isolate_local_settings():
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None)
    yield
    app.dependency_overrides.clear()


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


def test_missing_workbook_and_unimplemented_ai_are_explicit():
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, millennium_api_mode="http"
    )
    assert client.get("/api/contracts").status_code == 503
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, ai_provider="otro")
    assert (
        client.post(
            "/api/copilot/chat", json={"id_contrato": "MLN-1041", "question": "¿Por qué?"}
        ).status_code
        == 503
    )


def test_real_flow_uses_payments_and_requests_gps_only_for_selected_contract(
    tmp_path, make_workbook
):
    path = tmp_path / "payments.xlsx"
    cut = date(2026, 11, 1)
    make_workbook(
        path,
        [
            ("CLI00002", "ABCDEF0002", 1, date(2026, 10, 20), None, None),
            ("CLI00001", "ABCDEF0001", 1, date(2026, 10, 10), None, None),
        ],
    )
    requests = []

    def endpoint(request):
        requests.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "ok": True,
                "desde": "2026-10-31T05:00:00Z",
                "hasta": "2026-11-01T04:59:59Z",
                "historial": {"items": [{"positions": [{"t": "2026-10-31 12:00:00", "lat": 0}]}]},
            },
        )

    tracker = TrackerClient(
        "https://example.test", SecretStr("test"), httpx.MockTransport(endpoint)
    )
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, millennium_api_mode="http"
    )
    app.dependency_overrides[get_provider] = lambda: HttpMillennium(tracker, str(path), cut)

    response = client.get("/api/contracts")
    assert response.headers["cache-control"] == "no-store"
    queue = response.json()
    assert queue["source"] == "real"
    assert queue["total"] == 2
    assert queue["priority_count"] == 1
    assert queue["items"][0]["id_contrato"] == "CLI00001"
    assert queue["items"][0]["probability"] is None
    assert client.get("/api/contracts/CLI00001").json()["gps_status"] == "no consultada"
    assert requests == []

    detail = client.get("/api/contracts/CLI00001?gps=true")
    assert detail.json()["gps"]["observed_days"] == 1
    assert "ABCDEF0001" not in detail.text and '"lat"' not in detail.text
    assert requests == ["/code/ABCDEF0001"]
    chat = client.post(
        "/api/copilot/chat",
        json={"id_contrato": "CLI00001", "question": "¿Qué indica la cobertura GPS?"},
    ).json()
    assert chat["source"] == "real"
    assert "Reportes GPS" in chat["evidence"][0]["detail"]
    assert "%" not in chat["risk_summary"]
    assert client.get("/api/models/metrics").json()["status"] == "pendiente"
    assert client.get("/api/predictions/export").status_code == 409
