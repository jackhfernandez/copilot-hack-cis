"""LLM local con llamadas a herramientas (Ollama). Solo se admite un servidor en este equipo."""

import json
import os
import re

import httpx

from app.agent.planner import plain
from app.agent.tools import TOOLS, Session, ToolError
from app.agent.verify import for_model, unsupported_numbers

# Elegido con `python -m app.agent.evaluate` frente a qwen2.5:3b (ver docs/AGENTE.md).
DEFAULT_MODEL = "qwen3:1.7b"
MAX_ROUNDS = 4
MAX_TOOL_CALLS = 8
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

SYSTEM = """Eres Millennium Copilot, asistente de cobranza preventiva de vehículos en leasing.
Responde en español, breve y claro para un gestor de cobranzas.
Reglas obligatorias:
- Consulta las herramientas antes de afirmar cualquier dato. Usa solo cifras devueltas por ellas.
- La falta de señal GPS no significa que el vehículo estuvo detenido.
- Describe el uso del vehículo y su contrato; nunca juzgues la conducta personal del titular.
- Nunca propongas bloquear o apagar el vehículo, cobrar sanciones ni acciones automáticas.
- La acción recomendada es la que devuelve accion_recomendada y requiere revisión humana.
- No des ubicaciones ni inventes información.
- Copia las cifras tal como vienen; no calcules ni redondees por tu cuenta.
Qué herramienta usar:
- a quién revisar hoy: listar_prioridades; plan o capacidad: plan_cobranza
- por qué un contrato: explicar_riesgo; GPS: actividad_gps; qué hacer: accion_recomendada
- varios contratos: comparar_contratos; escenarios o dinero: comparar_escenarios
- cambio de la cartera: tendencia_cartera; resultado del 20%: resultado_priorizacion
- limitaciones: limitaciones_prediccion; informe: informe_ejecutivo"""

SANCTION = re.compile(r"\b(bloque\w*|apag\w*|inmoviliz\w*|embarg\w*|incaut\w*|multar\w*|multas?)\b")
NEGATION = re.compile(r"\b(no|nunca|ni|sin|prohib\w*|evit\w*)\b")
NUDGE = "Antes de responder, llama a la herramienta que corresponda para obtener los datos."


def breaks_policy(text: str) -> bool:
    """Una frase que menciona una sanción sin negarla o prohibirla invalida la respuesta."""
    return any(
        SANCTION.search(sentence) and not NEGATION.search(sentence)
        for sentence in re.split(r"[.;!?\n]+", plain(text))
    )


class LocalModelUnavailable(Exception):
    pass


def answer(
    session: Session,
    question: str,
    selected: str | None,
    *,
    base_url: str,
    model: str,
    transport: httpx.BaseTransport | None = None,
) -> str:
    try:
        url = httpx.URL(base_url)
    except httpx.InvalidURL:
        raise LocalModelUnavailable("URL del modelo local no válida.") from None
    if url.host not in LOCAL_HOSTS:
        raise LocalModelUnavailable("Solo se permite un modelo en este equipo (localhost).")
    user = question if not selected else f"Contrato seleccionado: {selected}.\n{question}"
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    schemas = [tool.schema(name) for name, tool in TOOLS.items()]
    calls = 0
    seen: list = [question, selected]
    try:
        with httpx.Client(
            base_url=url,
            timeout=httpx.Timeout(120, connect=2),
            transport=transport,
            trust_env=False,
        ) as client:
            for round_number in range(MAX_ROUNDS + 1):
                payload = {
                    "model": model,
                    "messages": messages,
                    "stream": False,
                    "options": {
                        "temperature": 0.1,
                        "num_ctx": 8192,
                        "num_predict": 500,
                        # Como máximo la mitad de los hilos del equipo.
                        "num_thread": max(1, (os.cpu_count() or 2) // 2),
                    },
                }
                if model.startswith("qwen3"):
                    payload["think"] = False
                if round_number < MAX_ROUNDS and calls < MAX_TOOL_CALLS:
                    payload["tools"] = schemas
                response = client.post("api/chat", json=payload)
                response.raise_for_status()
                message = response.json()["message"]
                requested = message.get("tool_calls") or []
                if not requested and not session.steps and round_number == 0:
                    messages.append({"role": "user", "content": NUDGE})
                    continue
                if not requested:
                    break
                messages.append(message)
                for call in requested[: MAX_TOOL_CALLS - calls]:
                    calls += 1
                    function = call.get("function") or {}
                    arguments = function.get("arguments") or {}
                    if isinstance(arguments, str):
                        arguments = json.loads(arguments)
                    try:
                        result = session.call(function.get("name", ""), arguments)
                    except ToolError as error:
                        result = {"error": str(error)}
                    shown = for_model(result)
                    seen.append(shown)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_name": function.get("name", ""),
                            "content": json.dumps(shown, ensure_ascii=False, default=str)[:6000],
                        }
                    )
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise LocalModelUnavailable("El modelo local no respondió.") from error
    text = re.sub(r"<think>.*?</think>", "", message.get("content") or "", flags=re.DOTALL).strip()
    if not session.steps or not text:
        raise LocalModelUnavailable("El modelo local respondió sin consultar evidencia.")
    if breaks_policy(text):
        raise LocalModelUnavailable("La respuesta del modelo local incumplía la política.")
    if unsupported_numbers(text, seen):
        raise LocalModelUnavailable(
            "La respuesta del modelo local contenía cifras que no salen de las herramientas."
        )
    return text
