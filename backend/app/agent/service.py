from app.agent import ollama, planner
from app.agent.tools import Session
from app.config import Settings
from app.schemas import ChatRequest, ChatResponse
from app.services.portfolio import PortfolioData


def limitations(data: PortfolioData, session: Session) -> list[str]:
    notes = []
    if data.source == "simulado":
        notes.append("Datos sintéticos de demostración: no describen la cartera real.")
    if data.report is None:
        notes.append("No hay modelo validado; las evidencias son históricas.")
    elif data.report.label_source != "oficial":
        notes.append("Etiquetas reconstruidas desde la planilla; faltan los estados oficiales.")
    if session.contract_id:
        notes.append("La falta de señal GPS no implica inactividad del vehículo.")
        notes.append("Los factores muestran asociaciones del modelo, no causas.")
    notes.append("Toda acción propuesta requiere revisión humana; el agente no ejecuta nada.")
    return notes


def respond(data: PortfolioData, request: ChatRequest, settings: Settings) -> ChatResponse:
    selected = request.id_contrato or None
    mode = request.engine or settings.ai_provider
    session = Session(data)
    engine, fallback, text = "local", None, None
    # Las solicitudes de sanción se rechazan por reglas, sin pasar por el LLM.
    if mode in ("auto", "ollama") and "sancion" not in planner.intents(request.question):
        model = settings.ai_model or ollama.DEFAULT_MODEL
        try:
            text = ollama.answer(
                session,
                request.question,
                selected,
                base_url=settings.ai_base_url,
                model=model,
            )
            engine = f"ollama:{model}"
            if session.contract_id and session.action is None:
                session.call("accion_recomendada", {"id_contrato": session.contract_id})
        except ollama.LocalModelUnavailable as error:
            session = Session(data)
            if mode == "ollama":
                fallback = f"{error} Respuesta generada por el planificador local."
    if text is None:
        text = planner.answer(session, request.question, selected)
    notes = limitations(data, session)
    if fallback:
        notes.insert(0, fallback)
    if engine != "local":
        notes.insert(
            0, "Texto redactado por un modelo local pequeño: contrástalo con la evidencia."
        )
    return ChatResponse(
        answer=text,
        id_contrato=session.contract_id,
        engine=engine,
        steps=session.steps,
        evidence=session.evidence,
        recommended_action=session.action,
        limitations=notes,
        source=data.source,
    )
