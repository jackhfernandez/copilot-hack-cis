"""Herramientas de solo lectura que el agente puede consultar.

Ninguna herramienta contacta clientes, modifica contratos ni aplica sanciones.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from app.schemas import Action, AgentStep, ContractDetail, Evidence, ImpactRequest
from app.services import cuotas
from app.services.portfolio import PortfolioData, impact, portfolio_summary
from ml.policy import business_rules, load_policy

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
    operative = report.operative
    result = {
        "modelo_operativo_todos_los_cortes": operative.all.recall_at_20 if operative else None,
        "seleccion_anidada": report.nested.model.recall_at_20 if report.nested else None,
        "regla_en_seleccion_anidada": report.nested.rule.recall_at_20 if report.nested else None,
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


def _trend(session: Session) -> tuple[dict, str]:
    report = session.data.report
    if report is None or not report.trend:
        return {"estado": "pendiente"}, "No hay historial semanal de la cartera."
    weeks = [point.model_dump(mode="json") for point in report.trend]
    first, last = report.trend[0], report.trend[-1]
    observed = [p for p in report.trend if p.new_default_rate is not None]
    summary = (
        f"Atraso de 1 a 6 días: {first.early_overdue} ({first.cutoff:%d/%m}) a "
        f"{last.early_overdue} ({last.cutoff:%d/%m}); en mora: {first.in_default} a "
        f"{last.in_default}."
    )
    session.add("Cartera", "Evolución semanal", summary)
    return {
        "semanas": weeks,
        "ultima_tasa_observada": observed[-1].new_default_rate if observed else None,
        "ultimo_corte_observado": str(observed[-1].cutoff) if observed else None,
        "primera_tasa_observada": observed[0].new_default_rate if observed else None,
        "esperados_corte_actual": last.expected_new_defaults,
        "resumen": summary,
    }, summary


def _top(session: Session) -> tuple[dict, str]:
    report = session.data.report
    if report is None:
        return {"estado": "pendiente"}, "No hay modelo validado."
    rules = business_rules()
    portfolio = portfolio_summary(session.data)
    # Selección anidada: la estimación menos optimista (sin parámetros optimizados).
    if report.nested:
        ours, rule = report.nested.model, report.nested.rule
        interval = report.uncertainty.get("nested_vs_rule")
    else:
        ours = report.operative.all if report.operative else report.gps_comparison.pagos.all
        rule = report.heuristic.all or report.heuristic.test
        interval = report.uncertainty.get("operative_vs_rule")
    result = {
        "fraccion": rules.priority_fraction,
        "contratos_en_alerta": portfolio.priority_count,
        "recall_modelo": ours.recall_at_20,
        "precision_modelo": ours.precision_at_20,
        "recall_regla": rule.recall_at_20,
        "positivos_evaluados": ours.positives,
        "intervalo_vs_regla": interval.model_dump() if interval else None,
        "atrasos_esperados_en_alerta": portfolio.expected_in_priority,
        "atrasos_esperados_total": portfolio.expected_new_defaults,
    }
    summary = (
        f"Priorizar el {rules.priority_fraction:.0%} capturó {percent(ours.recall_at_20)} de los "
        f"nuevos atrasos en validación (regla simple: {percent(rule.recall_at_20)})."
    )
    session.add("Modelo", "Resultado de priorizar el 20%", summary)
    return result, summary


def _limits(session: Session, id_contrato: str = "") -> tuple[dict, str]:
    report = session.data.report
    notes = []
    if session.data.source == "simulado":
        notes.append("Datos sintéticos de demostración: no describen la cartera real.")
    if report is None:
        notes.append("No hay modelo validado.")
    else:
        if report.label_source != "oficial":
            notes.append(
                "Etiquetas reconstruidas desde la planilla: faltan los estados semanales "
                "oficiales; los resultados son provisionales."
            )
        weeks = len(report.development_cutoffs) + len(report.test_cutoffs)
        notes.append(
            f"Solo {weeks} cortes semanales evaluables y {report.data.positives} atrasos "
            "etiquetados: alta varianza; no hay una prueba final independiente."
        )
        interval = report.gps_comparison.interval
        if interval and interval.low <= 0 <= interval.high:
            notes.append("El aporte del GPS no es concluyente (el intervalo incluye el cero).")
    result: dict = {"generales": notes}
    if id_contrato:
        item = session.contract(id_contrato)
        own = []
        if item.uncertainty:
            own.append(
                f"Entre {item.uncertainty.models} modelos cercanos la probabilidad va de "
                f"{percent(item.uncertainty.low)} a {percent(item.uncertainty.high)} "
                "(desacuerdo entre modelos, no un intervalo de confianza)."
            )
        if item.data_quality:
            own.extend(item.data_quality.notes or ["Datos suficientes para este contrato."])
        result["contrato"] = own
    summary = f"{len(notes)} limitaciones generales consultadas."
    session.add("Modelo", "Limitaciones", " ".join(result.get("contrato", []) or notes[:2]))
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


def _quotas_summary(item) -> dict:
    reason = " ".join(f.detail for f in item.factors if f.direction == "aumenta")
    return {
        "id_contrato": item.id_contrato,
        "cuota": item.cuota,
        "vencimiento": str(item.vencimiento),
        "contactar_el": str(item.contactar_el),
        "probabilidad": item.probability,
        "motivo": reason or "Sin factores que eleven el riesgo",
        "accion": item.action.titulo,
        "gps": item.gps.estado,
    }


def _quotas_top(session: Session, limite: int = 5) -> tuple[dict, str]:
    data = cuotas.load(session.data.directory)
    if not data.available:
        return {"estado": "pendiente"}, "No hay predicciones por cuota."
    rows = [item for item in data.items if item.prioritized][: max(1, min(int(limite), 25))]
    summary = (
        f"{len(rows)} de {data.priority_count} cuotas prioritarias; "
        f"{data.expected_late} atrasos esperados en {data.total} cuotas (estimación del modelo)."
    )
    session.add("Modelo", "Riesgo por cuota", summary + " " + cuotas.NOTE)
    return {
        "cuotas": [_quotas_summary(i) for i in rows],
        "total_prioritarias": data.priority_count,
        "total_cuotas": data.total,
        "nota": cuotas.NOTE,
    }, summary


def _quotas_plan(session: Session, capacidad: int = 20, diaria: int = 0) -> tuple[dict, str]:
    daily = max(1, min(int(diaria), 1000)) if diaria else None
    result = cuotas.plan(session.data.directory, max(1, min(int(capacidad), 1000)), daily)
    if not result.available:
        return {"estado": "pendiente"}, "No hay predicciones por cuota."
    share = result.share_of_expected
    summary = (
        f"Plan de {result.contacts} contactos ({len(result.selected)} cuotas); cubre "
        f"{result.expected_late_covered} atrasos esperados ({share:.0%}). Requiere revisión humana."
        if share is not None
        else f"Plan de {result.contacts} contactos."
    )
    session.add("Modelo", "Plan de cobranza por cuota", summary)
    return {
        "capacidad": result.capacity,
        "contactos": result.contacts,
        "sin_dia": result.unscheduled,
        "plan": [_quotas_summary(i) for i in result.selected],
        "por_dia": [d.model_dump(mode="json") for d in result.by_day],
        "atrasos_esperados_cubiertos": result.expected_late_covered,
        "proporcion_de_esperados": share,
        "exportar": f"/api/cuotas/export?capacity={result.capacity}"
        + (f"&daily={daily}" if daily else ""),
    }, summary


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
    "cuotas_prioritarias": Tool(
        "Cuotas con mayor riesgo de atraso (7+ días) y su fecha de contacto.",
        _quotas_top,
        {"limite": {"type": "integer"}},
    ),
    "plan_cuotas": Tool(
        "Plan de cobranza por cuota según la capacidad de gestión, ordenado por fecha.",
        _quotas_plan,
        {"capacidad": {"type": "integer"}, "diaria": {"type": "integer"}},
    ),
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
    "tendencia_cartera": Tool("Evolución semanal de la cartera y de los atrasos.", _trend),
    "resultado_priorizacion": Tool(
        "Qué se logra al priorizar el 20% de mayor riesgo, según validación.", _top
    ),
    "limitaciones_prediccion": Tool(
        "Limitaciones generales y, si se indica, incertidumbre de un contrato.",
        _limits,
        {"id_contrato": {"type": "string", "description": "Opcional"}},
    ),
    "politica_cobranza": Tool("Acciones permitidas y prohibidas.", _policy),
}
