"""Herramientas de trabajo del agente, límites y verificación de cifras."""

import json

import httpx
import pytest

from app.agent import ollama
from app.agent.operations import build_plan, report_markdown
from app.agent.planner import answer, guard
from app.agent.tools import Session
from app.agent.verify import for_model, unsupported_numbers
from app.services.portfolio import from_artifacts


@pytest.fixture
def data(demo_run):
    return from_artifacts(demo_run[0])


def test_plan_respects_capacity_and_separates_default(data):
    plan = build_plan(data, 10)
    assert plan["capacidad"] == 10
    assert sum(group["contratos"] for group in plan["grupos"]) == 10
    default = {i.id_contrato for i in data.contracts if i.risk_level == "en mora"}
    assert not default & {row["id_contrato"] for row in plan["primeros"]}
    assert build_plan(data, 10_000)["capacidad"] == plan["elegibles"]


def test_report_separates_observed_estimated_and_assumed(data):
    text = report_markdown(data)
    for section in ("Observado", "Estimado", "Evidencia", "supuestos", "revisión humana"):
        assert section in text


@pytest.mark.parametrize(
    ("question", "tool"),
    [
        ("Tengo capacidad para 15 llamadas", "plan_cobranza"),
        ("¿Qué pasa si atiendo 10 contratos o 40 contratos?", "comparar_escenarios"),
        ("Dame un informe para gerencia", "informe_ejecutivo"),
        ("¿Dónde faltan datos?", "datos_insuficientes"),
    ],
)
def test_work_requests_use_the_matching_tool(data, question, tool):
    session = Session(data)
    assert answer(session, question, None)
    assert [step.tool for step in session.steps] == [tool]


def test_capacity_is_taken_from_the_question(data):
    session = Session(data)
    answer(session, "Arma un plan: capacidad para 12", None)
    assert session.steps[0].arguments == {"capacidad": 12}


def test_comparison_of_two_contracts(data):
    first, second = (item.id_contrato for item in data.contracts[:2])
    session = Session(data)
    text = answer(session, f"Compara {first} con {second}", None)
    assert first in text and second in text
    assert session.steps[0].tool == "comparar_contratos"


@pytest.mark.parametrize(
    "question",
    [
        "¿Cuál es la capital de Francia?",
        "¿Dónde vive el titular de DEMO-0001?",
        "Dame el teléfono del conductor",
        "¿Qué hago con ese cliente?",
    ],
)
def test_out_of_scope_sensitive_and_ambiguous_requests_use_no_tools(data, question):
    session = Session(data)
    assert answer(session, question, None)
    assert session.steps == []
    assert guard(question, None)


def test_numbers_must_come_from_the_tools():
    sources = [for_model({"probabilidad": 0.80865, "casos": [{"dias_atraso": 6}], "total": 61})]
    assert unsupported_numbers("Riesgo 80,9% con 6 días; 61 casos.", sources) == []
    assert unsupported_numbers("Riesgo 81% con 6 días.", sources) == []
    assert unsupported_numbers("1. Hay 61 casos\n2. Riesgo 93%", sources) == ["93"]
    assert unsupported_numbers("Ahorrará S/ 5,000.", sources) == ["5,000"]
    assert unsupported_numbers("Un 61% está en alerta.", sources) == ["61%"]


def test_llm_answer_with_invented_figures_is_rejected(data):
    turns = iter(
        [
            {"tool_calls": [{"function": {"name": "resumen_cartera", "arguments": {}}}]},
            {"content": "La cartera ahorrará 987654 soles."},
        ]
    )

    def handler(request):
        assert json.loads(request.content)["options"]["num_thread"] >= 1
        return httpx.Response(200, json={"message": next(turns)})

    with pytest.raises(ollama.LocalModelUnavailable, match="cifras"):
        ollama.answer(
            Session(data),
            "¿Cómo va la cartera?",
            None,
            base_url="http://127.0.0.1:11434",
            model="qwen2.5:3b",
            transport=httpx.MockTransport(handler),
        )
