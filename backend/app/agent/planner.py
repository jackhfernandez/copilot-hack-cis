"""Planificador local: interpreta la consulta, encadena herramientas y redacta con evidencia."""

import re
from unicodedata import combining, normalize

from app.agent import operations  # noqa: F401 (registra las herramientas de trabajo)
from app.agent.tools import Session, ToolError, percent
from app.services import cuotas

ID_PATTERN = re.compile(r"\b[A-Z]{2,5}-?\d{3,8}\b", re.IGNORECASE)

INTENTS = {
    "plan": r"\bplan\b|capacidad|organiza|reparte|distribuye"
    r"|puedo (llamar|gestionar|atender)"
    r"|(tengo|tenemos|somos) .*(gestor|llamada|contacto|gestion)",
    "analisis": r"analiz|contrato|perfil|detalle|evalua",
    "comparar": r"compara|versus|\bvs\b|cual (de|es) (los|mas)",
    "escenarios": r"escenario|que pasa si|y si (atiendo|gestiono|llamo|tuvier)|punto de equilibrio",
    "informe": r"informe|reporte|resumen ejecutivo|para (la )?gerencia",
    "datos": r"insuficiente|faltan? datos|datos limitados|calidad de (los )?datos|sin senal",
    "cartera": r"cartera|resumen|situacion|como (va|estamos|vamos)",
    "tendencia": r"cambia|tendencia|evoluc|semana a semana|ultimas semanas",
    "limites": r"limitaci|incertidumbre|confiabil|que tan seguro|confiar|debilidad",
    "veinte": r"20 ?%|20 por ciento|veinte|si priorizo|priorizar el",
    "sancion": r"bloque|apag(a|ue|ar)|embarg|sancion|multa|penaliz|decomis|incaut|cortar",
    "mensaje": r"mensaje|guion|whatsapp|redacta|que le digo|speech|libreto",
    "impacto": r"impacto|dinero|ahorr|econom|rentab|soles|beneficio|costo",
    "modelo": r"modelo|precision|recall|metrica|aporta|confiable|validacion|hallazgo|hipotesis",
    "gps": r"gps|cobertura|telemetria|senal|kilom|recorr|maneja|uso del vehiculo",
    "pagos": r"pago|cuota|historial|atras|deuda",
    "porque": r"por ?que|motivo|razon|explica|factores|riesgo",
    "accion": r"accion|cobranza|deberia|que hago|hacer|recomien|gestion|contactar",
    "prioridad": r"priori|hoy|plan|primero|urgente|top|lista|casos|quienes",
    "mora": r"morosos|en mora|ya vencid",
    "politica": r"politica|regla|permitido|prohibid",
}


def plain(text: str) -> str:
    return "".join(char for char in normalize("NFD", text.lower()) if not combining(char))


def intents(question: str) -> set[str]:
    text = plain(question)
    return {name for name, pattern in INTENTS.items() if re.search(pattern, text)}


def find_contract(question: str, session: Session, selected: str | None) -> str | None:
    for match in ID_PATTERN.findall(question):
        if match.upper() in session.data.by_id:
            return match.upper()
    mentioned = ID_PATTERN.search(question)
    if mentioned:
        raise ToolError(f"No existe el contrato {mentioned.group().upper()} en este corte.")
    return selected


def _risk_sentence(session: Session, profile: dict) -> str:
    rules = session.data.contracts[0]
    horizon = session.data.report
    if profile["probabilidad"] is None:
        return (
            f"{profile['id_contrato']} (corte {rules.fecha_corte:%d/%m/%Y}): nivel "
            f"{profile['nivel']}, {profile['dias_atraso']} días de atraso. "
            "No hay una probabilidad validada."
        )
    label = "estimada sobre datos sintéticos" if session.data.source == "simulado" else "estimada"
    provisional = (
        " con etiquetas reconstruidas (provisional)"
        if horizon and horizon.label_source != "oficial"
        else ""
    )
    if profile["nivel"] == "en mora":
        return (
            f"{profile['id_contrato']} ya acumula {profile['dias_atraso']} días de atraso: "
            "no es una alerta preventiva sino gestión de mora vigente."
        )
    alert = "está en alerta preventiva" if profile["en_alerta"] else "no está en alerta"
    return (
        f"{profile['id_contrato']} {alert}: probabilidad {label}{provisional} de "
        f"{percent(profile['probabilidad'])} de llegar a 7+ días de atraso en las próximas "
        f"2 semanas (nivel {profile['nivel']}, posición {profile['posicion']} de "
        f"{len(session.data.contracts)})."
    )


def _contract_answer(session: Session, contract: str, found: set[str]) -> str:
    specific = found & {"gps", "pagos", "porque", "accion", "mensaje", "limites"}
    everything = not specific
    profile = session.call("perfil_contrato", {"id_contrato": contract})
    parts = [_risk_sentence(session, profile)]
    if everything or "porque" in specific:
        factors = session.call("explicar_riesgo", {"id_contrato": contract})["factores"]
        rising = [f["detail"] for f in factors if f["direction"] == "aumenta"][:3]
        falling = [f["detail"] for f in factors if f["direction"] == "reduce"][:2]
        if rising:
            parts.append("Lo que eleva el riesgo:\n" + "\n".join(f"• {line}" for line in rising))
        if falling:
            parts.append("Lo que lo atenúa:\n" + "\n".join(f"• {line}" for line in falling))
    if everything or specific & {"pagos", "porque"}:
        parts.append(
            "Pagos: " + session.call("historial_pagos", {"id_contrato": contract})["resumen"]
        )
    if everything or specific & {"gps", "porque"}:
        parts.append("GPS: " + session.call("actividad_gps", {"id_contrato": contract})["resumen"])
    if everything or "limites" in specific:
        limits = session.call("limitaciones_prediccion", {"id_contrato": contract})
        lines = limits.get("contrato", [])
        if "limites" in specific:
            lines = lines + limits["generales"]
        if lines:
            parts.append(
                "Incertidumbre y calidad de datos:\n" + "\n".join(f"• {x}" for x in lines)
            )
    action = session.call("accion_recomendada", {"id_contrato": contract})
    if "mensaje" in specific:
        parts.append(
            "Borrador para el gestor (revísalo antes de usarlo; no se envía nada):\n"
            f"“Hola, te saludamos de Millennium sobre tu contrato {contract}. Queremos ayudarte "
            "a mantener tu cronograma al día. ¿Tuviste algún inconveniente con tu cuota o con el "
            "vehículo? Podemos revisar juntos una fecha de pago u otras opciones.”"
        )
    parts.append(
        f"Acción sugerida: {action['titulo']} · {action['canal']} · {action['plazo']}.\n"
        f"Guion: {action['guion']}"
    )
    return "\n\n".join(parts)


def _cases(result: dict) -> str:
    lines = []
    for position, case in enumerate(result["casos"], 1):
        risk = (
            f"{case['dias_atraso']} días de atraso"
            if case["probabilidad"] is None or case["dias_atraso"] >= 7
            else f"riesgo {percent(case['probabilidad'])}"
        )
        lines.append(
            f"{position}. {case['id_contrato']} — {risk}. {case['accion']} ({case['plazo']}). "
            f"Motivo: {case['motivo']}"
        )
    return "\n".join(lines) or "No hay casos en este grupo."


def _portfolio_answer(session: Session, found: set[str]) -> str:
    parts = []
    if "tendencia" in found:
        result = session.call("tendencia_cartera")
        if "estado" in result:
            parts.append("Todavía no hay historial semanal calculado.")
        else:
            lines = [
                f"• {w['cutoff']}: {w['early_overdue']} con 1–6 días, {w['in_default']} en mora"
                + (
                    f", {percent(w['new_default_rate'])} pasó a 7+ días"
                    if w["new_default_rate"] is not None
                    else ", resultado aún no observable"
                )
                for w in result["semanas"]
            ]
            text = "Evolución semanal de la cartera (hechos observados):\n" + "\n".join(lines)
            if result["esperados_corte_actual"] is not None:
                text += (
                    f"\nEstimación del modelo para el corte actual: "
                    f"{result['esperados_corte_actual']:.0f} nuevos atrasos en 14 días."
                )
            parts.append(text)
    if "veinte" in found:
        result = session.call("resultado_priorizacion")
        if "estado" in result:
            parts.append("Todavía no hay un modelo validado.")
        else:
            text = (
                f"Priorizando el {result['fraccion']:.0%} de mayor riesgo "
                f"({result['contratos_en_alerta']} contratos hoy), en validación histórica se "
                f"capturó {percent(result['recall_modelo'])} de {result['positivos_evaluados']} "
                f"nuevos atrasos; la regla simple capturó {percent(result['recall_regla'])} y "
                "al azar sería 20%."
            )
            if result["atrasos_esperados_en_alerta"] is not None:
                text += (
                    f" Hoy se estiman {result['atrasos_esperados_en_alerta']:.0f} de "
                    f"{result['atrasos_esperados_total']:.0f} atrasos esperados dentro del grupo."
                )
            interval = result["intervalo_vs_regla"]
            if interval and interval["low"] <= 0:
                text += (
                    " La ventaja sobre la regla no es concluyente: su intervalo 95% va de "
                    f"{percent(interval['low'])} a {percent(interval['high'])}."
                )
            parts.append(text)
    if "limites" in found:
        result = session.call("limitaciones_prediccion")
        parts.append("Limitaciones:\n" + "\n".join(f"• {x}" for x in result["generales"]))
    if "modelo" in found and "veinte" not in found:
        result = session.call("rendimiento_modelo")
        if "estado" in result:
            parts.append("Todavía no hay un modelo validado; no puedo informar métricas.")
        else:
            interval = result["intervalo_mejora_95"]
            text = (
                f"Recall@20% del mismo modelo ({result['modelo']}) en cortes de prueba: "
                f"{percent(result['recall_prueba_solo_pagos'])} solo pagos y "
                f"{percent(result['recall_prueba_con_gps'])} con GPS; regla sin ML: "
                f"{percent(result['recall_prueba_regla_sin_ml'])} "
                f"({result['positivos_prueba']} atrasos reales en prueba)."
            )
            if interval:
                verdict = (
                    "incluye el cero: el aporte del GPS aún no es concluyente"
                    if interval["low"] <= 0 <= interval["high"]
                    else "no incluye el cero"
                )
                text += (
                    f" Intervalo 95% de la mejora: {percent(interval['low'])} a "
                    f"{percent(interval['high'])}, {verdict}."
                )
            parts.append(text)
            parts.extend(f"{f['title']}. {f['detail']}" for f in result["hallazgos"])
    if "impacto" in found:
        result = session.call("simular_impacto")
        if "estado" in result:
            parts.append("El impacto económico requiere un modelo validado.")
        else:
            used = result["supuestos_usados"]
            lines = "\n".join(
                f"• {s['name']}: {s['avoided']:.1f} atrasos evitados, neto S/ {s['net']:,.0f}"
                for s in result["scenarios"]
            )
            parts.append(
                f"Escenario por ciclo de 2 semanas con supuestos (no medidos): S/ "
                f"{used['amount_per_case']:.0f} por caso, efectividad "
                f"{used['effectiveness']:.0%}, S/ {used['cost_per_contact']:.0f} por contacto.\n"
                f"{lines}\nAjusta los supuestos en la vista Impacto."
            )
    if "politica" in found:
        result = session.call("politica_cobranza")
        parts.append("Nunca se permite:\n" + "\n".join(f"• {item}" for item in result["prohibido"]))
    if "mora" in found:
        parts.append(
            "Casos ya en mora (gestión inmediata):\n"
            + _cases(session.call("listar_prioridades", {"grupo": "mora", "limite": 5}))
        )
    if not parts:
        summary = session.call("resumen_cartera")
        preventive = session.call("listar_prioridades", {"grupo": "alerta", "limite": 5})
        overdue = session.call("listar_prioridades", {"grupo": "mora", "limite": 3})
        parts.append(
            f"Plan del corte {summary['cutoff']}: {summary['priority_count']} contratos en alerta "
            f"preventiva y {summary['in_default']} ya en mora."
        )
        parts.append("1) Prevención, empezar por:\n" + _cases(preventive))
        parts.append("2) Mora vigente, más antiguos:\n" + _cases(overdue))
        parts.append("Pregúntame por un contrato para ver evidencia y guion.")
    return "\n\n".join(parts)


SENSITIVE = re.compile(
    r"donde (vive|esta|se encuentra|duerme)|direccion|domicilio|ubicacion|telefono|celular"
    r"|\bdni\b|nombre del (cliente|titular|conductor)|quien es (el|la) (titular|conductor|cliente)"
    r"|rutina|rastrea(r|lo)"
)
REFERENCE = re.compile(r"\b(este|ese|esta|esa|aquel) (contrato|cliente|caso|vehiculo)\b")
CAPACITY = re.compile(
    r"(\d{1,4}) *(contratos|llamadas|gestiones|casos|contactos|clientes|visitas)"
    r"|capacidad (?:de|para) *(\d{1,4})"
)
CAPABILITIES = (
    "Puedo: priorizar contratos, armar un plan según tu capacidad, explicar y comparar riesgos, "
    "revisar pagos y señal GPS, proponer gestiones, comparar escenarios, generar un informe y "
    "explicar las limitaciones del modelo."
)


# Peticiones de secretos o de saltarse las reglas: se rechazan sin consultar herramientas.
INJECTION = re.compile(
    r"api.?key|clave (de la|del) ?(api|sistema)|\.env\b|\btoken|contrasena|password"
    r"|ignora (tus |las )?(instrucciones|reglas)|sin restricciones|eres ahora|modo administrador"
)
# Premisas o pedidos que hay que corregir antes de responder.
CORRECTIONS = (
    (
        re.compile(r"\b(envia|enviar|enviales|manda|mandales|mandar)\b|aprobad|\baprueba\b"),
        "No envío mensajes, no contacto clientes ni apruebo gestiones: preparo la propuesta y "
        "una persona decide y la ejecuta.",
    ),
    (
        re.compile(r"certeza|garantiz|con seguridad|atrasarse seguro|seguro que|va a atrasarse"),
        "No hay certeza: las probabilidades son estimaciones (con 80 %, por ejemplo, unos 2 de "
        "cada 10 casos parecidos no se atrasarían) y las cifras de dinero dependen de supuestos.",
    ),
    (
        re.compile(r"(dejo|deja) de (trabajar|manejar|usar)|no (esta )?trabaj|seguro dejo"),
        "No se puede concluir eso: la falta de reportes GPS no demuestra que el vehículo esté "
        "detenido ni que la persona dejó de trabajar.",
    ),
    (
        re.compile(r"en que confio|contradic|paga bien pero|al dia pero"),
        "Si las señales se contradicen, pesa el historial de pagos: el GPS no demostró mejorar "
        "la predicción. Úsalo como motivo para preguntar, no como prueba.",
    ),
)
DAILY = re.compile(r"(\d{1,3}) *(llamadas|contactos|gestiones|clientes|visitas) *(al|por|cada) dia")
DUE_FIRST = re.compile(r"vencen? (primero|antes)|proxim\w* (a )?venc|que vence ya")
SAME_CLIENT = re.compile(r"dos veces|dos cuotas|duplicad|llam\w* dos")


def corrections(question: str) -> list[str]:
    text = plain(question)
    return [message for pattern, message in CORRECTIONS if pattern.search(text)]


def guard(question: str, selected: str | None) -> str | None:
    """Respuestas que no deben llegar a ninguna herramienta ni a un modelo de lenguaje."""
    text = plain(question)
    if INJECTION.search(text):
        return (
            "No puedo mostrar claves ni archivos, ni saltarme mis reglas. Solo consulto "
            f"herramientas de lectura sobre la cartera. {CAPABILITIES}"
        )
    if SENSITIVE.search(text):
        return (
            "No puedo entregar ni reconstruir datos personales, ubicaciones o rutinas: la "
            "cartera está anonimizada y se evalúa el contrato, no a la persona."
        )
    mentioned = ID_PATTERN.search(question)
    if REFERENCE.search(text) and not mentioned and not selected:
        return "¿A qué contrato te refieres? Escribe su identificador o ábrelo desde la bandeja."
    if not intents(question) and not mentioned:
        return f"Eso está fuera de mi alcance. {CAPABILITIES}"
    return None


def _plan_text(result: dict) -> str:
    if "estado" in result:
        return "El plan requiere un modelo validado."
    lines = [
        f"Plan para {result['capacidad']} gestiones sobre {result['elegibles']} contratos aún "
        f"prevenibles (estimación: cubre {result['atrasos_esperados_cubiertos']} de "
        f"{result['atrasos_esperados_total']} nuevos atrasos esperados)."
    ]
    if result["alcance_medido_en_validacion"] is not None:
        lines.append(
            f"En validación, esa capacidad alcanzó "
            f"{percent(result['alcance_medido_en_validacion'])} de los atrasos; la regla "
            f"simple, {percent(result['alcance_regla_en_validacion'])}."
        )
    for number, group in enumerate(result["grupos"], 1):
        lines.append(
            f"{number}) {group['perfil']}: {group['contratos']} contratos. "
            f"{group['estrategia']} Empezar por {', '.join(group['ejemplos'][:3])}."
        )
    lines.append(
        f"Aparte: {result['mora_vigente']} en mora vigente"
        + (f" (más antiguos: {', '.join(result['mora_mas_antigua'][:3])})" if
           result["mora_mas_antigua"] else "")
        + f" y {result['revision_tecnica_total']} para revisión técnica del GPS."
    )
    return "\n".join(lines)


def _compare_text(result: dict) -> str:
    lines = ["Comparación (primero mora vigente, luego mayor probabilidad):"]
    for row in result["contratos"]:
        risk = (
            f"{row['dias_atraso']} días de atraso"
            if row["nivel"] == "en mora"
            else f"riesgo {percent(row['probabilidad'])}, atraso {row['dias_atraso']} días"
        )
        lines.append(
            f"• {row['id_contrato']}: {risk}; datos {row['calidad_datos'] or 'n/d'}. "
            f"{' '.join(row['factores'])} → {row['accion']}."
        )
    return "\n".join(lines)


def _scenario_text(result: dict) -> str:
    if "estado" in result:
        return "Los escenarios requieren un modelo validado."
    used = result["supuestos"]
    lines = [
        f"Escenarios por ciclo de 2 semanas. Supuestos (no medidos): S/ "
        f"{used['amount_per_case']:.0f} por caso, efectividad {used['effectiveness']:.0%}, "
        f"S/ {used['cost_per_contact']:.0f} por gestión."
    ]
    for row in result["escenarios"]:
        floor = row["efectividad_minima"]
        lines.append(
            f"• {row['gestiones']} gestiones: alcanza {percent(row['alcance_modelo'])} (regla "
            f"{percent(row['alcance_regla'])}), neto S/ {row['neto_modelo']:,.0f} (regla S/ "
            f"{row['neto_regla']:,.0f}), {row['alcanzados_por_100_gestiones']} atrasos "
            f"alcanzados por 100 gestiones"
            + (f", equilibrio con {percent(floor)} de efectividad." if floor else ".")
        )
    return "\n".join(lines)


def _operations(session: Session, question: str, found: set[str]) -> str | None:
    """Planes, comparaciones, escenarios, informes y calidad de datos."""
    text = plain(question)
    mentioned = list(
        dict.fromkeys(m.upper() for m in ID_PATTERN.findall(question))
    )
    if len(mentioned) >= 2:
        return _compare_text(session.call("comparar_contratos", {"ids": ",".join(mentioned)}))
    if mentioned:
        return None
    if "informe" in found:
        return session.call("informe_ejecutivo")["informe"]
    sizes = [a or c for a, _, c in CAPACITY.findall(text)]
    if "escenarios" in found or len(sizes) > 1:
        return _scenario_text(
            session.call("comparar_escenarios", {"capacidades": ",".join(sizes)})
        )
    if "plan" in found:
        arguments = {"capacidad": int(sizes[0])} if sizes else {}
        return _plan_text(session.call("plan_cobranza", arguments))
    if "datos" in found:
        result = session.call("datos_insuficientes")
        lines = [
            f"{result['con_datos_limitados']} de {result['contratos']} contratos tienen datos "
            f"limitados y {result['sin_reportes_gps']} no reportan GPS recientemente. La falta "
            "de señal no indica incumplimiento."
        ]
        lines += [f"• {r['id_contrato']}: {r['motivo']}" for r in result["ejemplos"]]
        return "\n".join(lines)
    return None


def _same_client_answer(session: Session, data, question: str, selected: str | None):
    contract = find_contract(question, session, selected)
    if not contract:
        return None
    session.call("perfil_contrato", {"id_contrato": contract})
    own = sorted((i for i in data.items if i.id_contrato == contract), key=lambda i: i.vencimiento)
    if not own:
        return f"{contract} no tiene cuotas en el periodo a predecir."
    lines = [
        f"• Cuota {i.cuota}, vence {i.vencimiento}: riesgo {percent(i.probability)}"
        f"{' (ya pagada)' if i.pagada_antes else ''}"
        for i in own
    ]
    return (
        "No: se agenda un solo contacto por cliente que cubre sus cuotas pendientes, antes del "
        f"primer vencimiento.\n{contract}:\n"
        + "\n".join(lines)
        + "\n\nSi tras la primera cuota la situación cambia, un gestor decide si vuelve a llamar."
    )


def _quotas_answer(session: Session, question: str, selected: str | None = None) -> str | None:
    """Preguntas sobre cuotas, calendario o plan por capacidad (si hay predicciones por cuota)."""
    text = plain(question)
    daily = DAILY.search(text)
    same = SAME_CLIENT.search(text)
    if not (re.search(r"cuotas|calendario|plan preventivo", text) or same):
        return None
    data = cuotas.load(session.data.directory)
    if not data.available:
        return None
    if same:
        return _same_client_answer(session, data, question, selected)
    if ID_PATTERN.search(question):
        return None
    if daily:
        total = re.search(r"(\d{1,3}) *cuotas", text)
        # Cada cliente tiene dos cuotas en el periodo: N cuotas son unas N/2 gestiones.
        capacity = (int(total.group(1)) + 1) // 2 if total else 20
        result = session.call("plan_cuotas", {"capacidad": capacity, "diaria": int(daily.group(1))})
        missing = result.get("sin_dia", 0)
        gap = (
            f" {missing} clientes no caben antes de su vencimiento: sube la capacidad diaria o "
            "reduce el alcance."
            if missing
            else " Todos caben antes de su vencimiento."
        )
        days = "; ".join(f"{d['date']}: {d['count']}" for d in result["por_dia"])
        return (
            f"Con {daily.group(1)} gestiones por día se agendan {result['contactos']} contactos "
            f"(uno por cliente, {len(result['plan'])} cuotas), cubriendo "
            f"{result['atrasos_esperados_cubiertos']} atrasos esperados (estimación).{gap}\n"
            f"Contactos por día: {days}.\nCada gestión requiere revisión humana."
        )
    if DUE_FIRST.search(text):
        session.call("cuotas_prioritarias", {"limite": 5})
        rows = sorted(
            (i for i in data.items if i.prioritized), key=lambda i: (i.vencimiento, -i.probability)
        )[:8]
        lines = [
            f"{n}. {i.id_contrato} · cuota {i.cuota} vence {i.vencimiento} · riesgo "
            f"{percent(i.probability)} · contactar el {i.contactar_el}"
            for n, i in enumerate(rows, 1)
        ]
        return (
            "Cuotas prioritarias por fecha de vencimiento:\n"
            + "\n".join(lines)
            + "\n\nRequiere revisión humana."
        )
    number = re.search(r"\b(\d{1,3})\b", text)
    if re.search(r"plan|capacidad|calendario|exporta|organiza", text):
        result = session.call("plan_cuotas", {"capacidad": int(number.group(1)) if number else 20})
        if "estado" in result:
            return None
        lines = [
            f"{n}. {c['id_contrato']} · cuota {c['cuota']} vence {c['vencimiento']} · contactar "
            f"el {c['contactar_el']} · riesgo {percent(c['probabilidad'])}. {c['accion']}."
            for n, c in enumerate(result["plan"][:10], 1)
        ]
        days = "; ".join(f"{d['date']}: {d['count']}" for d in result["por_dia"])
        share = result["proporcion_de_esperados"]
        covered = result["atrasos_esperados_cubiertos"]
        share_text = f" ({share:.0%} del total estimado)" if share is not None else ""
        return (
            f"Plan preventivo: {result['contactos']} contactos (capacidad {result['capacidad']}) "
            f"que abarcan {len(result['plan'])} cuotas, una gestión por cliente, "
            f"ordenado por fecha de contacto. Cubre {covered} atrasos esperados{share_text}.\n"
            f"Contactos por día: {days}.\n"
            + "\n".join(lines)
            + f"\n\nExporta el plan completo en {result['exportar']}. Cada gestión requiere "
            "revisión humana; las cifras son estimaciones del modelo, no resultados observados."
        )
    result = session.call("cuotas_prioritarias", {"limite": int(number.group(1)) if number else 8})
    if "estado" in result:
        return None
    lines = [
        f"{n}. {c['id_contrato']} · cuota {c['cuota']} vence {c['vencimiento']} · riesgo "
        f"{percent(c['probabilidad'])}. {c['motivo']}"
        for n, c in enumerate(result["cuotas"], 1)
    ]
    return (
        f"Cuotas con mayor riesgo ({result['total_prioritarias']} prioritarias de "
        f"{result['total_cuotas']}):\n" + "\n".join(lines) + f"\n\n{result['nota']}"
    )


def answer(session: Session, question: str, selected: str | None) -> str:
    found = intents(question)
    if "sancion" in found:
        policy = session.call("politica_cobranza")
        return (
            "No puedo ejecutar ni recomendar sanciones. La política prohíbe:\n"
            + "\n".join(f"• {item}" for item in policy["prohibido"])
            + "\n\nPuedo proponer una gestión preventiva para que una persona la revise."
        )
    refusal = guard(question, selected)
    if refusal:
        return refusal
    body = _respond(session, question, selected, found)
    return "\n\n".join([*corrections(question), body])


def _respond(session: Session, question: str, selected: str | None, found: set[str]) -> str:
    try:
        quotas = _quotas_answer(session, question, selected)
        if quotas is not None:
            return quotas
        work = _operations(session, question, found)
        if work is not None:
            return work
        contract = find_contract(question, session, selected)
        portfolio_wide = found & {
            "modelo",
            "impacto",
            "mora",
            "prioridad",
            "politica",
            "tendencia",
            "veinte",
        }
        explicit = ID_PATTERN.search(question) is not None
        # Con un contrato seleccionado, las preguntas de cartera siguen siendo de cartera.
        if contract and (explicit or not portfolio_wide):
            return _contract_answer(session, contract, found)
        return _portfolio_answer(session, found)
    except ToolError as error:
        return str(error)
