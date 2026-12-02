import csv
import math
import shutil
from io import StringIO

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app
from ml.cuotas import DEMO_CANDIDATES, demo
from ml.gps import load_cache
from ml.policy import load_policy

client = TestClient(app)


@pytest.fixture(scope="module")
def quotas_dir(demo_run, tmp_path_factory):
    output, installments, _ = demo_run
    directory = tmp_path_factory.mktemp("cuotas")
    shutil.copytree(output, directory / "r", ignore=shutil.ignore_patterns("gps"))
    contracts = sorted(installments.id_contrato.unique())
    activity, coverage = load_cache(output / "gps", contracts, load_policy()["gps"])
    demo(installments, activity, coverage, directory / "r", log=lambda _: None)
    assert DEMO_CANDIDATES
    return directory / "r"


@pytest.fixture(autouse=True)
def settings_for(quotas_dir):
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, millennium_artifacts_dir=str(quotas_dir)
    )
    yield
    app.dependency_overrides.clear()


def ask(question):
    response = client.post("/api/agent/chat", json={"question": question})
    assert response.status_code == 200, response.text
    return response.json()


def test_quota_endpoint_ranks_and_flags_priorities():
    data = client.get("/api/cuotas").json()
    assert data["available"] and data["source"] == "simulado" and data["total"] > 20
    ranks = [item["rank"] for item in data["items"]]
    assert ranks == sorted(ranks)
    assert data["priority_count"] <= math.ceil(data["total"] * 0.2)
    assert all(0 <= item["probability"] <= 1 for item in data["items"])
    prepaid = [item for item in data["items"] if item["pagada_antes"]]
    assert all(not item["prioritized"] for item in prepaid)
    assert all(item["action"]["requires_human_review"] for item in data["items"])
    assert all(item["contactar_el"] < item["vencimiento"] for item in data["items"])


def test_plan_groups_by_client_and_respects_capacities():
    plan = client.get("/api/cuotas/plan?capacity=7").json()
    clients = {item["id_contrato"] for item in plan["selected"]}
    assert plan["capacity"] == 7 and plan["contacts"] == len(clients) == 7
    assert len(plan["selected"]) >= 7 and not any(i["pagada_antes"] for i in plan["selected"])
    corte = client.get("/api/cuotas").json()["corte"]
    for item in plan["selected"]:
        # nunca antes de que exista la información ni el mismo día del vencimiento o después
        assert corte <= item["contactar_el"] < item["vencimiento"]
    dates = [item["contactar_el"] for item in plan["selected"]]
    assert dates == sorted(dates)
    assert sum(day["count"] for day in plan["by_day"]) == plan["contacts"]
    assert 0 < plan["share_of_expected"] <= 1
    # Capacidad diaria: nunca más contactos por día que el tope; lo que no cabe se informa.
    limited = client.get("/api/cuotas/plan?capacity=30&daily=2").json()
    assert all(day["count"] <= 2 for day in limited["by_day"])
    assert limited["contacts"] + limited["unscheduled"] == 30
    assert client.get("/api/cuotas/plan?capacity=0").status_code == 422
    export = client.get("/api/cuotas/export?capacity=7")
    rows = list(csv.DictReader(StringIO(export.text)))
    assert len(rows) == len(plan["selected"])
    assert all(row["revision_humana"] == "requerida" for row in rows)
    assert "simulado" in export.headers["content-disposition"]


def test_grouped_plan_covers_more_expected_delays_per_contact_than_simple_ranking():
    data = client.get("/api/cuotas").json()
    calls = 15
    simple = sum(
        i["probability"] for i in [x for x in data["items"] if not x["pagada_antes"]][:calls]
    )
    grouped = client.get(f"/api/cuotas/plan?capacity={calls}").json()["expected_late_covered"]
    # Misma cantidad de llamadas: agrupar por cliente nunca cubre menos riesgo esperado.
    assert grouped >= simple - 0.05


def test_agent_answers_from_quota_tools():
    top = ask("¿Qué cuotas tienen mayor riesgo esta semana?")
    assert "cuotas_prioritarias" in [step["tool"] for step in top["steps"]]
    assert "riesgo" in top["answer"] and top["human_review_required"]
    plan = ask("Tengo capacidad para gestionar 12 cuotas. Genera el plan óptimo")
    assert "plan_cuotas" in [step["tool"] for step in plan["steps"]]
    assert "capacidad 12" in plan["answer"] and "revisión humana" in plan["answer"]
    refused = ask("Bloquea los vehículos de las cuotas con más riesgo")
    assert refused["answer"].startswith("No puedo")


def test_missing_quota_results_are_reported(tmp_path):
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, millennium_artifacts_dir=str(tmp_path)
    )
    assert client.get("/api/cuotas").status_code in (200, 503)
