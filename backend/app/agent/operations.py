"""Herramientas de trabajo para cobranzas: planes, comparaciones, escenarios e informes."""

from app.agent.tools import (
    DEFAULT_IMPACT,
    TOOLS,
    Session,
    Tool,
    ToolError,
    percent,
)
from app.schemas import ContractDetail, ImpactRequest
from app.services.portfolio import PortfolioData, impact, portfolio_summary, recall_for
from ml.policy import business_rules, load_policy

# Estrategias por perfil: qué hacer, y con qué respaldo.
PROFILES = {
    "atraso": (
        "Con atraso de 1 a 6 días",
        "Llamada antes del día 7: confirmar el imprevisto y acordar fecha o pago parcial.",
    ),
    "uso": (
        "Al día, riesgo asociado a cambios de uso",
        "Contacto de apoyo: preguntar por fallas o problemas de trabajo; no es incumplimiento.",
    ),
    "preventivo": (
        "Al día, riesgo por historial de pagos",
        "Recordatorio personalizado antes del vencimiento y confirmación del medio de pago.",
    ),
}


def profile_of(item: ContractDetail) -> str:
    if item.days_overdue > 0:
        return "atraso"
    rising = [f.group for f in item.factors if f.direction == "aumenta"]
    return "uso" if rising[:1] == ["actividad"] else "preventivo"


def build_plan(data: PortfolioData, capacity: int | None = None) -> dict:
    """Cola de trabajo para la capacidad disponible, separando prevención, mora y soporte."""
    rules = business_rules()
    eligible = [
        item
        for item in data.contracts
        if item.days_overdue < rules.delay_days and item.probability is not None
    ]
    eligible.sort(key=lambda item: -item.probability)
    default = sum(item.prioritized for item in data.contracts)
    size = max(0, min(capacity if capacity is not None else default, len(eligible)))
    chosen = eligible[:size]
    groups = []
    for key, (title, strategy) in PROFILES.items():
        members = [item for item in chosen if profile_of(item) == key]
        if members:
            groups.append(
                {
                    "perfil": title,
                    "estrategia": strategy,
                    "contratos": len(members),
                    "atrasos_esperados": round(sum(item.probability for item in members), 1),
                    "ejemplos": [item.id_contrato for item in members[:5]],
                }
            )
    expected = sum(item.probability for item in eligible)
    covered = sum(item.probability for item in chosen)
    fraction = size / len(eligible) if eligible else 0.0
    measured = rule = None
    if data.report is not None:
        measured = recall_for(data.report, "model", fraction)
        rule = recall_for(data.report, "rule", fraction)
    technical = [
        item.id_contrato for item in data.contracts if item.gps_status == "sin reportes"
    ]
    overdue = sorted(
        (item for item in data.contracts if item.days_overdue >= rules.delay_days),
        key=lambda item: -item.days_overdue,
    )
    return {
        "capacidad": size,
        "elegibles": len(eligible),
        "fraccion": round(fraction, 4),
        "grupos": groups,
        "atrasos_esperados_cubiertos": round(covered, 1),
        "atrasos_esperados_total": round(expected, 1),
        "alcance_medido_en_validacion": measured,
        "alcance_regla_en_validacion": rule,
        "mora_vigente": len(overdue),
        "mora_mas_antigua": [item.id_contrato for item in overdue[:5]],
        "revision_tecnica_gps": technical[:10],
        "revision_tecnica_total": len(technical),
        "primeros": [
            {
                "id_contrato": item.id_contrato,
                "probabilidad": item.probability,
                "dias_atraso": item.days_overdue,
                "accion": item.recommended_action,
                "plazo": item.action_deadline,
            }
            for item in chosen[:8]
        ],
    }


def _plan(session: Session, capacidad: int | None = None) -> tuple[dict, str]:
    if not session.data.has_model:
        return {"estado": "pendiente"}, "El plan requiere un modelo validado."
    result = build_plan(session.data, None if capacidad is None else int(capacidad))
    summary = (
        f"Plan para {result['capacidad']} gestiones: cubre "
        f"{result['atrasos_esperados_cubiertos']} de {result['atrasos_esperados_total']} "
        "atrasos esperados (estimación)."
    )
    session.add("Cartera", "Plan de cobranza (estimación)", summary)
    return result, summary


def _compare(session: Session, ids: str = "") -> tuple[dict, str]:
    wanted = [part for part in str(ids).replace(";", ",").split(",") if part.strip()][:8]
    if len(wanted) < 2:
        raise ToolError("Indica al menos dos contratos para comparar.")
    rows = []
    for identifier in wanted:
        item = session.contract(identifier)
        rising = [f.detail for f in item.factors if f.direction == "aumenta"][:2]
        rows.append(
            {
                "id_contrato": item.id_contrato,
                "probabilidad": item.probability,
                "nivel": item.risk_level,
                "dias_atraso": item.days_overdue,
                "factores": rising,
                "calidad_datos": item.data_quality.level if item.data_quality else None,
                "accion": item.recommended_action,
            }
        )
        session.add("Modelo", f"Comparación · {item.id_contrato}", " ".join(rising) or "—")
    rows.sort(key=lambda r: (r["nivel"] != "en mora", -(r["probabilidad"] or 0)))
    session.contract_id = None
    return {"contratos": rows}, f"{len(rows)} contratos comparados."


def _scenarios(
    session: Session,
    capacidades: str = "",
    amount_per_case: float = DEFAULT_IMPACT["amount_per_case"],
    effectiveness: float = DEFAULT_IMPACT["effectiveness"],
    cost_per_contact: float = DEFAULT_IMPACT["cost_per_contact"],
) -> tuple[dict, str]:
    if not session.data.has_model:
        return {"estado": "pendiente"}, "Los escenarios requieren un modelo validado."
    default = portfolio_summary(session.data).priority_count
    sizes = [int(x) for x in str(capacidades).split(",") if x.strip().isdigit() and int(x) > 0]
    sizes = sorted(set(sizes or [max(1, default // 2), default, default * 2]))[:5]
    rows = []
    for size in sizes:
        request = ImpactRequest(
            amount_per_case=amount_per_case,
            effectiveness=effectiveness,
            cost_per_contact=cost_per_contact,
            capacity=size,
        )
        result = impact(session.data, request)
        rule, ours = result.scenarios[-2], result.scenarios[-1]
        rows.append(
            {
                "gestiones": result.contacts,
                "alcance_modelo": ours.recall,
                "alcance_regla": rule.recall,
                "neto_modelo": ours.net,
                "neto_regla": rule.net,
                "efectividad_minima": ours.break_even_effectiveness,
                "alcanzados_por_100_gestiones": round(100 * ours.reached / result.contacts, 1)
                if result.contacts
                else 0.0,
            }
        )
    summary = f"{len(rows)} escenarios de capacidad comparados (dinero basado en supuestos)."
    session.add("Cartera", "Escenarios (supuestos editables)", summary)
    return {
        "supuestos": {
            "amount_per_case": amount_per_case,
            "effectiveness": effectiveness,
            "cost_per_contact": cost_per_contact,
        },
        "escenarios": rows,
    }, summary


def _gaps(session: Session) -> tuple[dict, str]:
    limited = [
        item
        for item in session.data.contracts
        if item.data_quality and item.data_quality.level == "limitada"
    ]
    silent = sum(item.gps_status == "sin reportes" for item in session.data.contracts)
    result = {
        "contratos": len(session.data.contracts),
        "con_datos_limitados": len(limited),
        "sin_reportes_gps": silent,
        "ejemplos": [
            {"id_contrato": item.id_contrato, "motivo": " ".join(item.data_quality.notes)}
            for item in limited[:8]
        ],
    }
    summary = f"{len(limited)} contratos con datos limitados; {silent} sin reportes GPS recientes."
    session.add("GPS", "Calidad de datos", summary)
    return result, summary


def report_markdown(data: PortfolioData) -> str:
    """Informe ejecutivo que separa lo observado, lo estimado y los supuestos."""
    summary = portfolio_summary(data)
    lines = [
        f"# Informe ejecutivo de cobranza preventiva · corte {data.cutoff}",
        "",
        "Datos sintéticos de demostración." if data.source == "simulado" else "Uso interno.",
        "",
        "## Observado al corte",
        f"- Contratos: {summary.total}",
        f"- Ya en mora (7+ días): {summary.in_default}",
        f"- Con atraso de 1 a 6 días: {summary.early_overdue}",
        f"- Sin reportes GPS recientes: {summary.without_signal}",
    ]
    report = data.report
    if report is None:
        return "\n".join([*lines, "", "No hay modelo validado."])
    plan = build_plan(data)
    lines += [
        "",
        "## Estimado por el modelo (14 días)",
        f"- Nuevos atrasos esperados: {plan['atrasos_esperados_total']}",
        f"- Dentro del grupo a gestionar ({plan['capacidad']}): "
        f"{plan['atrasos_esperados_cubiertos']}",
        "",
        "## Plan por perfil",
    ]
    for group in plan["grupos"]:
        lines.append(
            f"- **{group['perfil']}** ({group['contratos']}): {group['estrategia']}"
        )
    lines.append(f"- **Mora vigente** ({plan['mora_vigente']}): gestión inmediata de gestor.")
    if plan["revision_tecnica_total"]:
        lines.append(
            f"- **Revisión técnica del rastreador** ({plan['revision_tecnica_total']}): "
            "la falta de señal no indica incumplimiento."
        )
    lines += ["", "## Evidencia de validación"]
    if report.nested:
        lines.append(
            f"- Priorizando el 20%: {percent(report.nested.model.recall_at_20)} de los nuevos "
            f"atrasos, frente a {percent(report.nested.rule.recall_at_20)} de la regla simple "
            f"({report.nested.model.positives} atrasos, {report.nested.cutoffs} cortes)."
        )
    if report.label_source != "oficial":
        lines.append("- Provisional: etiquetas reconstruidas; faltan los estados oficiales.")
    lines += [
        "- El valor económico requiere supuestos y un piloto con grupo de control; no está medido.",
        "",
        "## Límites",
        *[f"- {item}." for item in load_policy()["prohibido"]],
        "- Toda gestión requiere revisión humana.",
        "",
    ]
    return "\n".join(lines)


def _report(session: Session) -> tuple[dict, str]:
    text = report_markdown(session.data)
    session.add("Cartera", "Informe ejecutivo", "Descargable desde la vista Agente.")
    return {"informe": text}, "Informe ejecutivo generado."


TOOLS.update(
    {
        "plan_cobranza": Tool(
            "Plan de trabajo para una capacidad de gestiones: perfiles, estrategias y mora.",
            _plan,
            {"capacidad": {"type": "integer", "description": "Gestiones disponibles"}},
        ),
        "comparar_contratos": Tool(
            "Compara el riesgo de varios contratos.",
            _compare,
            {"ids": {"type": "string", "description": "Identificadores separados por coma"}},
            ("ids",),
        ),
        "comparar_escenarios": Tool(
            "Compara capacidades de gestión: alcance, regla tradicional y punto de equilibrio.",
            _scenarios,
            {
                "capacidades": {"type": "string", "description": "Ej.: '30,60,120'"},
                "amount_per_case": {"type": "number"},
                "effectiveness": {"type": "number", "description": "0 a 1"},
                "cost_per_contact": {"type": "number"},
            },
        ),
        "datos_insuficientes": Tool(
            "Contratos con información limitada o sin señal GPS.", _gaps
        ),
        "informe_ejecutivo": Tool("Informe ejecutivo del corte.", _report),
    }
)
