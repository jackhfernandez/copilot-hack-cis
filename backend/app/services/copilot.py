from typing import Protocol
from unicodedata import combining, normalize

from app.schemas import ChatResponse, ContractDetail
from ml.preprocessing import BusinessRules


class CopilotProvider(Protocol):
    def answer(
        self, contract: ContractDetail, question: str, rules: BusinessRules
    ) -> ChatResponse: ...


class MockCopilot:
    def answer(self, contract: ContractDetail, question: str, rules: BusinessRules) -> ChatResponse:
        text = "".join(char for char in normalize("NFD", question.lower()) if not combining(char))
        asks_about_gps = any(word in text for word in ("gps", "cobertura", "telemetria"))
        focus = "GPS" if asks_about_gps else "Pagos"
        evidence = sorted(contract.evidence, key=lambda item: item.source != focus)
        reason = contract.factors[0].detail
        if focus == "GPS":
            reason = evidence[0].detail
        elif any(word in text for word in ("accion", "cobranza", "deberia")):
            reason = f"{contract.alert_reason}. {contract.recommended_action}"
        probability = f"{contract.probability:.2%}".replace(".", ",")
        return ChatResponse(
            risk_summary=(
                f"Riesgo simulado de {probability} de alcanzar {rules.delay_days}+ días de atraso "
                f"durante los próximos {rules.horizon_days} días desde el corte."
            ),
            alert_reason=reason,
            evidence=evidence,
            recommended_action=contract.recommended_action,
            limitations=[
                "Este puntaje ilustrativo no sustituye una predicción validada.",
                f"Cobertura GPS {contract.gps.status}; la falta de señal no implica inactividad.",
                "La acción propuesta requiere revisión humana.",
            ],
        )
