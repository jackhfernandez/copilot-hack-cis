"""Herramientas de solo lectura que el agente puede consultar.

Ninguna herramienta contacta clientes, modifica contratos ni aplica sanciones.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from app.schemas import Action, AgentStep, ContractDetail, Evidence, ImpactRequest
from app.services.portfolio import PortfolioData, impact, portfolio_summary
from ml.policy import load_policy

DEFAULT_IMPACT = {"amount_per_case": 150.0, "effectiveness": 0.15, "cost_per_contact": 3.0}


class ToolError(Exception):
    pass


def percent(value: float | None) -> str:
    return "n/d" if value is None else f"{value:.1%}".replace(".", ",")


@dataclass
class Session:
    """Acumula la traza, la evidencia y la acción propuesta durante una respuesta."""

    data: PortfolioData
    steps: list[AgentStep] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    action: Action | None = None
    contract_id: str | None = None

    def call(self, name: str, arguments: dict | None = None) -> dict:
        if name not in TOOLS:
            raise ToolError(f"Herramienta desconocida: {name}")
        arguments = {
            key: value
            for key, value in (arguments or {}).items()
            if key in TOOLS[name].parameters and isinstance(value, str | int | float)
        }
        try:
            result, summary = TOOLS[name].run(self, **arguments)
        except (TypeError, ValueError) as error:
            raise ToolError(f"Argumentos no válidos para {name}.") from error
        self.steps.append(AgentStep(tool=name, arguments=arguments, summary=summary))
        return result

    def contract(self, id_contrato: str) -> ContractDetail:
        contract = self.data.by_id.get(str(id_contrato).strip().upper())
        if contract is None:
            raise ToolError(f"No existe el contrato {str(id_contrato)[:40]} en este corte.")
        self.contract_id = contract.id_contrato
        return contract

    def add(self, source: str, label: str, detail: str) -> None:
        item = Evidence(source=source, label=label, detail=detail)
        if item not in self.evidence:
            self.evidence.append(item)


def _portfolio(session: Session) -> tuple[dict, str]:
    summary = portfolio_summary(session.data).model_dump(mode="json")
    detail = (
        f"{summary['total']} contratos; {summary['priority_count']} en alerta preventiva; "
        f"{summary['in_default']} ya en mora; {summary['early_overdue']} con atraso menor."
    )
    session.add("Cartera", f"Corte {session.data.cutoff}", detail)
    return summary, detail


def _priorities(session: Session, limite: int = 5, grupo: str = "alerta") -> tuple[dict, str]:
    limit = max(1, min(int(limite), 20))
    rows = [
        item
        for item in session.data.contracts
        if (item.risk_level == "en mora" if grupo == "mora" else item.prioritized)
    ]
    if grupo == "mora":
        rows = sorted(rows, key=lambda item: -item.days_overdue)
    result = [
        {
            "id_contrato": item.id_contrato,
            "probabilidad": item.probability,
            "dias_atraso": item.days_overdue,
            "motivo": item.alert_reason,
            "accion": item.recommended_action,
            "plazo": item.action_deadline,
        }
        for item in rows[:limit]
    ]
    return {"casos": result, "total": len(rows)}, f"{len(result)} de {len(rows)} casos ({grupo})."


def _profile(session: Session, id_contrato: str) -> tuple[dict, str]:
    item = session.contract(id_contrato)
    result = {
        "id_contrato": item.id_contrato,
        "corte": str(item.fecha_corte),
        "probabilidad": item.probability,
        "nivel": item.risk_level,
        "posicion": item.rank,
        "en_alerta": item.prioritized,
        "dias_atraso": item.days_overdue,
        "cuotas_abiertas": item.overdue_installments,
        "proximo_vencimiento": str(item.next_due_date) if item.next_due_date else None,
    }
    summary = f"{item.id_contrato}: nivel {item.risk_level}, riesgo {percent(item.probability)}."
    return result, summary


def _payments(session: Session, id_contrato: str) -> tuple[dict, str]:
    item = session.contract(id_contrato)
    evidence = next(entry for entry in item.evidence if entry.source == "Pagos")
    session.add("Pagos", evidence.label, evidence.detail)
    recent = [
        {"vencimiento": str(p.due_date), "dias_atraso": p.days_late} for p in item.payments[-8:]
    ]
    return {"resumen": evidence.detail, "ultimas_cuotas": recent}, evidence.detail


def _gps(session: Session, id_contrato: str) -> tuple[dict, str]:
    item = session.contract(id_contrato)
    evidence = next(entry for entry in item.evidence if entry.source == "GPS")
    detail = evidence.detail
    week = [day for day in item.series[-7:] if day.km is not None]
    before = [day for day in item.series[-28:-7] if day.km is not None]
    now = sum(day.km for day in week) / len(week) if week else None
    then = sum(day.km for day in before) / len(before) if before else None
    if now is not None and then:
        detail += (
            f" Km por día con señal: {now:.0f} en los últimos 7 días frente a "
            f"{then:.0f} en las 3 semanas previas ({(now - then) / then:+.0%})."
        )
    elif item.series:
        detail += " No hay suficientes días con señal para comparar el kilometraje."
    session.add("GPS", evidence.label, detail)
    result = {
        "cobertura": item.gps.model_dump(mode="json"),
        "km_dia_7d": now,
        "km_dia_previo": then,
        "variables": item.signals,
        "resumen": detail,
    }
    return result, detail


def _explain(session: Session, id_contrato: str) -> tuple[dict, str]:
    item = session.contract(id_contrato)
    if not item.factors:
        summary = "Sin modelo entrenado: la prioridad se basa solo en cuotas vencidas."
        return {"factores": [], "nota": summary}, summary
    for factor in item.factors[:3]:
        verb = "Eleva" if factor.direction == "aumenta" else "Reduce"
        session.add("Modelo", f"{verb} el riesgo", factor.detail)
    result = [
        factor.model_dump(include={"label", "direction", "detail"}) for factor in item.factors
    ]
    rising = sum(factor.direction == "aumenta" for factor in item.factors)
    return {"factores": result}, f"{rising} factores elevan el riesgo."


def _action(session: Session, id_contrato: str) -> tuple[dict, str]:
    item = session.contract(id_contrato)
    session.action = item.action
    result = item.action.model_dump() | {"prohibido": load_policy()["prohibido"]}
    return result, f"{item.action.titulo} ({item.action.plazo}); requiere revisión humana."


def _model(session: Session) -> tuple[dict, str]:
    report = session.data.report
    if report is None:
        return {"estado": "pendiente"}, "No hay modelo validado."
    comparison = report.gps_comparison
    interval = comparison.interval
    result = {
        "modelo": report.selected.model,
        "variables": report.selected.feature_set,
        "etiquetas": report.label_source,
        "recall_prueba_solo_pagos": comparison.pagos.test.recall_at_20,
        "recall_prueba_con_gps": comparison.pagos_gps.test.recall_at_20,
        "recall_desarrollo_solo_pagos": comparison.pagos.development.recall_at_20,
        "recall_desarrollo_con_gps": comparison.pagos_gps.development.recall_at_20,
        "recall_prueba_regla_sin_ml": report.heuristic.test.recall_at_20,
        "positivos_prueba": comparison.pagos.test.positives,
        "intervalo_mejora_95": interval.model_dump() if interval else None,
        "hallazgos": [finding.model_dump() for finding in report.findings],
    }
    summary = (
        f"Recall@20% en prueba: {percent(comparison.pagos.test.recall_at_20)} solo pagos, "
        f"{percent(comparison.pagos_gps.test.recall_at_20)} con GPS."
    )
    session.add("Modelo", "Validación temporal", summary)
    return result, summary


def _impact(
    session: Session,
    amount_per_case: float = DEFAULT_IMPACT["amount_per_case"],
    effectiveness: float = DEFAULT_IMPACT["effectiveness"],
    cost_per_contact: float = DEFAULT_IMPACT["cost_per_contact"],
) -> tuple[dict, str]:
    if not session.data.has_model:
        return {"estado": "pendiente"}, "El impacto requiere un modelo validado."
    request = ImpactRequest(
        amount_per_case=amount_per_case,
        effectiveness=effectiveness,
        cost_per_contact=cost_per_contact,
    )
    result = impact(session.data, request).model_dump(mode="json")
    result["supuestos_usados"] = request.model_dump()
    ours = result["scenarios"][-1]
    summary = (
        f"Escenario con supuestos editables: {ours['avoided']:.1f} atrasos evitados, "
        f"beneficio neto S/ {ours['net']:,.0f} por ciclo."
    )
    session.add("Cartera", "Escenario de impacto (supuestos)", summary)
    return result, summary


def _policy(session: Session) -> tuple[dict, str]:
    policy = load_policy()
    session.add("Política", "Límites de cobranza", "; ".join(policy["prohibido"]) + ".")
    return (
        {"acciones": policy["acciones"], "prohibido": policy["prohibido"]},
        "Reglas de cobranza y límites consultados.",
    )


@dataclass(frozen=True)
class Tool:
    description: str
    run: Callable
    parameters: dict[str, dict] = field(default_factory=dict)
    required: tuple[str, ...] = ()

    def schema(self, name: str) -> dict:
        return {
            "type": "function",
            "function": {
                "name": name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": self.parameters,
                    "required": list(self.required),
                },
            },
        }


CONTRACT = {"id_contrato": {"type": "string", "description": "Identificador del contrato"}}


def _contract_tool(description: str, run: Callable) -> Tool:
    return Tool(description, run, CONTRACT, ("id_contrato",))


TOOLS: dict[str, Tool] = {
    "resumen_cartera": Tool("Indicadores agregados de la cartera en el corte.", _portfolio),
    "listar_prioridades": Tool(
        "Casos priorizados para gestionar. grupo: 'alerta' (preventivo) o 'mora'.",
        _priorities,
        {"limite": {"type": "integer"}, "grupo": {"type": "string", "enum": ["alerta", "mora"]}},
    ),
    "perfil_contrato": _contract_tool("Riesgo, nivel y situación de un contrato.", _profile),
    "historial_pagos": _contract_tool("Cuotas y atrasos observados antes del corte.", _payments),
    "actividad_gps": _contract_tool("Cobertura de señal y uso del vehículo.", _gps),
    "explicar_riesgo": _contract_tool("Factores del modelo para un contrato.", _explain),
    "accion_recomendada": _contract_tool("Gestión sugerida por la política.", _action),
    "rendimiento_modelo": Tool("Métricas validadas y aporte del GPS.", _model),
    "simular_impacto": Tool(
        "Escenario económico con supuestos.",
        _impact,
        {
            "amount_per_case": {"type": "number", "description": "S/ en riesgo por caso"},
            "effectiveness": {"type": "number", "description": "0 a 1"},
            "cost_per_contact": {"type": "number", "description": "S/ por contacto"},
        },
    ),
    "politica_cobranza": Tool("Acciones permitidas y prohibidas.", _policy),
}
