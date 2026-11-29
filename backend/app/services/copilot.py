from typing import Protocol
from unicodedata import combining, normalize

from app.schemas import ChatResponse, ContractDetail
from ml.preprocessing import BusinessRules


class CopilotProvider(Protocol):
    def answer(
        self, contract: ContractDetail, question: str, rules: BusinessRules
    ) -> ChatResponse: ...


def question_text(question: str) -> str:
    return "".join(char for char in normalize("NFD", question.lower()) if not combining(char))


def asks_about_gps(question: str) -> bool:
    return any(word in question_text(question) for word in ("gps", "cobertura", "telemetria"))


class MockCopilot:
    def answer(self, contract: ContractDetail, question: str, rules: BusinessRules) -> ChatResponse:
        text = question_text(question)
        focus = "GPS" if asks_about_gps(question) else "Pagos"
        evidence = sorted(contract.evidence, key=lambda item: item.source != focus)
        reason = evidence[0].detail
        if focus != "GPS" and any(word in text for word in ("accion", "cobranza", "deberia")):
            reason = f"{contract.alert_reason}. {contract.recommended_action}"
        if contract.probability is None:
            summary = f"Datos del corte {contract.fecha_corte:%d/%m/%Y}: {contract.alert_reason}."
            model_limit = "No hay una probabilidad validada. Las evidencias son históricas."
        else:
            probability = f"{contract.probability:.2%}".replace(".", ",")
            summary = (
                f"Riesgo simulado de {probability} de alcanzar {rules.delay_days}+ días de atraso "
                f"durante los próximos {rules.horizon_days} días desde el corte."
            )
            model_limit = "Este puntaje ilustrativo no sustituye una predicción validada."
        return ChatResponse(
            risk_summary=summary,
            alert_reason=reason,
            evidence=evidence,
            recommended_action=contract.recommended_action,
            limitations=[
                model_limit,
                f"Cobertura GPS {contract.gps.status}; la falta de señal no implica inactividad.",
                "La acción propuesta requiere revisión humana.",
            ],
            source=contract.source,
        )
