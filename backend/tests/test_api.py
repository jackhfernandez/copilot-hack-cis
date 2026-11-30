import csv
import json
import shutil
from datetime import date
from io import StringIO

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.agent import ollama
from app.agent.tools import Session
from app.config import Settings, get_settings
from app.main import app
from app.routes.api import get_provider
from app.services import portfolio
from app.services.millennium import HttpMillennium
from app.services.tracker import TrackerClient

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def demo(demo_run, tmp_path):
    directory = tmp_path / "results"
    shutil.copytree(demo_run[0], directory, ignore=shutil.ignore_patterns("gps"))
    settings = Settings(_env_file=None, millennium_artifacts_dir=str(directory))
    app.dependency_overrides[get_settings] = lambda: settings
    return directory


def ask(question, contract=None):
    response = client.post("/api/agent/chat", json={"question": question, "id_contrato": contract})
    assert response.status_code == 200, response.text
    return response.json()


def test_demo_workflow_with_model_results(demo):
    assert client.get("/api/health").json()["model_ready"]
    queue = client.get("/api/contracts").json()
    assert queue["source"] == "simulado" and queue["has_model"]
    assert queue["total"] == 160
    preventable = [item for item in queue["items"] if item["risk_level"] != "en mora"]
    assert preventable == queue["items"][: len(preventable)]
    probabilities = [item["probability"] for item in preventable]
    assert sorted(probabilities, reverse=True) == probabilities
    assert queue["items"][0]["rank"] == 1 and queue["items"][0]["prioritized"]
    alerts = client.get("/api/alerts").json()
    assert len(alerts) == queue["priority_count"] > 0

    contract = alerts[0]["id_contrato"]
    detail = client.get(f"/api/contracts/{contract}").json()
    assert detail["factors"] and detail["series"] and detail["action"]["requires_human_review"]
    assert client.get("/api/contracts/desconocido").status_code == 404

    summary = client.get("/api/portfolio").json()
    assert summary["total"] == 160 and summary["expected_new_defaults"] > 0
    metrics = client.get("/api/models/metrics").json()
    assert metrics["status"] == "disponible"
    assert metrics["report"]["gps_comparison"]["pagos"]["test"]["positives"] > 0

    export = client.get("/api/predictions/export")
    assert "predicciones-simuladas.csv" in export.headers["content-disposition"]
    assert len(list(csv.DictReader(StringIO(export.text)))) == 160
    assert client.get("/api/alerts/export").status_code == 200

    scenario = client.post(
        "/api/impact",
        json={"amount_per_case": 100, "effectiveness": 0.5, "cost_per_contact": 1},
    ).json()
    assert [row["name"] for row in scenario["scenarios"]][-1] == "Millennium Copilot"
    assert scenario["scenarios"][0]["recall"] == 0.2


def test_human_review_is_recorded_and_validated(demo):
    contract = client.get("/api/alerts").json()[0]["id_contrato"]
    url = f"/api/contracts/{contract}/review"
    assert client.post(url, json={"decision": "enviar"}).status_code == 422
    saved = client.post(url, json={"decision": "ajustada", "note": "Llamar mañana"})
    assert saved.status_code == 200
    assert client.get(f"/api/contracts/{contract}").json()["review"]["note"] == "Llamar mañana"
    assert client.get("/api/portfolio").json()["reviewed"] == 1
    assert json.loads((demo / "revisiones.json").read_text("utf-8"))


def test_agent_uses_tools_and_stays_within_policy(demo):
    contract = client.get("/api/alerts").json()[0]["id_contrato"]
    reply = ask("Analiza este contrato", contract)
    assert [step["tool"] for step in reply["steps"]] == [
        "perfil_contrato",
        "explicar_riesgo",
        "historial_pagos",
        "actividad_gps",
        "limitaciones_prediccion",
        "accion_recomendada",
    ]
    assert reply["human_review_required"] and reply["recommended_action"]
    assert contract in reply["answer"] and reply["evidence"]

    gps = ask(f"¿Cómo está el GPS de {contract}?")
    assert "actividad_gps" in [step["tool"] for step in gps["steps"]]
    plan = ask("¿A quién gestiono hoy?", contract)
    assert "listar_prioridades" in [step["tool"] for step in plan["steps"]]
    assert "Recall@20%" in ask("¿El GPS aporta al modelo?")["answer"]
    assert "simular_impacto" in [s["tool"] for s in ask("¿Qué impacto económico tiene?")["steps"]]
    refused = ask("Bloquea el vehículo de este cliente", contract)
    assert refused["answer"].startswith("No puedo") and refused["recommended_action"] is None
    assert "No existe" in ask("Analiza DEMO-9999")["answer"]
    assert client.post("/api/agent/chat", json={"question": "  "}).status_code == 422


def test_local_llm_tool_loop_and_guardrails(demo):
    data = portfolio.from_artifacts(demo)
    contract = data.contracts[0].id_contrato

    def model(final):
        def handler(request):
            messages = json.loads(request.content)["messages"]
            if messages[-1]["role"] != "tool":
                call = {
                    "function": {
                        "name": "perfil_contrato",
                        "arguments": {"id_contrato": contract},
                    }
                }
                return httpx.Response(200, json={"message": {"tool_calls": [call]}})
            return httpx.Response(200, json={"message": {"content": final}})

        return httpx.MockTransport(handler)

    def run(final, url="http://127.0.0.1:11434"):
        session = Session(data)
        text = ollama.answer(
            session, "Analiza", contract, base_url=url, model="m", transport=model(final)
        )
        return text, session

    text, session = run("<think>x</think>Conviene llamar. No bloquear el vehículo.")
    assert text.startswith("Conviene") and session.steps[0].tool == "perfil_contrato"
    with pytest.raises(ollama.LocalModelUnavailable, match="política"):
        run("Se debe apagar el vehículo.")
    assert not ollama.breaks_policy("No se permite bloquear o apagar el vehículo.")
    assert ollama.breaks_policy("Recomiendo bloquear la unidad. No hay más datos.")
    with pytest.raises(ollama.LocalModelUnavailable, match="localhost"):
        run("ok", url="https://llm.example.com")


def test_unreachable_llm_falls_back_to_local_planner(demo):
    settings = Settings(
        _env_file=None,
        millennium_artifacts_dir=str(demo),
        ai_base_url="http://127.0.0.1:1",
    )
    app.dependency_overrides[get_settings] = lambda: settings
    reply = client.post(
        "/api/agent/chat", json={"question": "Plan de hoy", "engine": "ollama"}
    ).json()
    assert reply["engine"] == "local" and "generada por reglas" in reply["limitations"][0]


def test_results_never_cross_between_demo_and_real(demo):
    app.dependency_overrides[get_provider] = lambda: HttpMillennium(
        TrackerClient("https://example.test", SecretStr("t")), "", date(2026, 11, 1)
    )
    response = client.get("/api/contracts")
    assert response.status_code == 503 and "simulado" in response.json()["detail"]


def test_missing_results_and_foreign_hosts(tmp_path):
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, millennium_artifacts_dir=str(tmp_path)
    )
    assert client.get("/api/contracts").status_code == 503
    assert client.get("/api/health", headers={"host": "evil.example"}).status_code == 400


def test_real_flow_without_model_uses_payments_and_on_demand_gps(tmp_path, make_workbook):
    path = tmp_path / "payments.xlsx"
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
        _env_file=None,
        millennium_api_mode="http",
        millennium_artifacts_dir=str(tmp_path / "out"),
    )
    app.dependency_overrides[get_provider] = lambda: HttpMillennium(
        tracker, str(path), date(2026, 11, 1)
    )

    response = client.get("/api/contracts")
    assert response.headers["cache-control"] == "no-store"
    queue = response.json()
    assert queue["source"] == "real" and not queue["has_model"]
    assert queue["total"] == 2 and queue["priority_count"] == 1
    assert queue["items"][0]["id_contrato"] == "CLI00001"
    assert queue["items"][0]["probability"] is None
    assert requests == []

    detail = client.get("/api/contracts/CLI00001?gps=true")
    assert detail.json()["gps"]["observed_days"] == 1
    assert "ABCDEF0001" not in detail.text and '"lat"' not in detail.text
    assert requests == ["/code/ABCDEF0001"]
    reply = ask("¿Qué hago con este contrato?", "CLI00001")
    assert reply["source"] == "real" and "%" not in reply["answer"]
    assert client.get("/api/models/metrics").json()["status"] == "pendiente"
    assert client.get("/api/predictions/export").status_code == 409
    impact = {"amount_per_case": 100, "effectiveness": 0.1, "cost_per_contact": 1}
    assert client.post("/api/impact", json=impact).status_code == 409
