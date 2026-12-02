"""Genera la presentación PDF (7 láminas) a partir de métricas agregadas locales.

Solo usa cifras agregadas de metrics.json; las capturas deben ser de la demo sintética.
El PDF se guarda fuera del repositorio.

    python entregables\\laminas.py --metricas <metrics.json> --capturas <carpeta> --salida <pdf>
"""

import argparse
import base64
import html
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

CSS = """
@page { size: 1280px 720px; margin: 0 }
* { box-sizing: border-box; margin: 0; padding: 0 }
body { font-family: 'Segoe UI', Inter, sans-serif; color: #17243a }
section { width: 1280px; height: 720px; padding: 52px 64px; position: relative;
  page-break-after: always; overflow: hidden; background: #f5f7fb }
section.dark { background: #0f1b31; color: white }
.eyebrow { font-size: 14px; font-weight: 700; letter-spacing: .16em; color: #2455ce;
  text-transform: uppercase; margin-bottom: 10px }
.dark .eyebrow { color: #93c5fd }
h1 { font-size: 40px; line-height: 1.15; margin-bottom: 18px; max-width: 1100px }
p, li { font-size: 19px; line-height: 1.45 }
ul { padding-left: 22px } li { margin-bottom: 8px }
.grid { display: grid; gap: 18px } .two { grid-template-columns: 1fr 1fr }
.three { grid-template-columns: repeat(3, 1fr) } .four { grid-template-columns: repeat(4, 1fr) }
.card { background: white; color: #17243a; border: 1px solid #e0e6ef; border-radius: 16px;
  padding: 20px 22px }
.card h3 { font-size: 18px; margin-bottom: 8px } .card p, .card li { font-size: 16px }
.big { font-size: 50px; font-weight: 800; color: #2455ce; line-height: 1.1 }
.orange { color: #c2410c }
table { width: 100%; border-collapse: collapse; background: white; border-radius: 14px }
th, td { text-align: left; padding: 10px 14px; border-bottom: 1px solid #e0e6ef; font-size: 17px }
th { font-size: 13px; text-transform: uppercase; letter-spacing: .08em; color: #54647d }
tr.us td { background: #eef4ff; font-weight: 700 }
h1.s4 { font-size: 31px; margin-bottom: 8px }
.tight th, .tight td { padding: 4px 12px; font-size: 14px }
.tight + .grid .card p { font-size: 14px }
img { width: 100%; border-radius: 12px; border: 1px solid #e0e6ef; display: block }
.note { font-size: 14px; color: #54647d } .dark .note { color: #b6c2d9 }
.foot { position: absolute; bottom: 18px; left: 64px; right: 64px; display: flex;
  justify-content: space-between; font-size: 12px; color: #7a879c }
.flow { display: flex; gap: 10px; align-items: stretch; margin: 16px 0 }
.flow div { flex: 1; background: white; color: #17243a; border: 2px solid #2455ce;
  border-radius: 12px; padding: 12px; font-size: 15px; text-align: center }
.flow span { align-self: center; font-size: 22px; color: #2455ce }
"""


def pct(value: float | None, digits: int = 1) -> str:
    return "n/d" if value is None else f"{value * 100:.{digits}f}%".replace(".", ",")


def pp(value: float) -> str:
    return f"{value * 100:+.1f} pp".replace(".", ",")


def picture(folder: Path, name: str) -> str:
    path = folder / name
    if not path.is_file():
        return ""
    data = base64.b64encode(path.read_bytes()).decode()
    return f'<img src="data:image/png;base64,{data}">'


def build(m: dict, shots: Path, extra: Path, quotas: dict | None = None) -> str:
    tested = json.loads((extra / "experimentos.json").read_text(encoding="utf-8"))
    experiments = len(tested["results"]) - 1 + len(tested["tuned"]["results"])
    if tested["accepted"] or any(r["accepted"] for r in tested["tuned"]["results"]):
        raise SystemExit("Hay experimentos aceptados: actualiza el texto de las láminas.")
    reports = json.loads((extra / "agente_evaluacion.json").read_text(encoding="utf-8"))
    agent = next(r for r in reports if r["engine"].startswith("qwen3"))
    by_name = {row["strategy"]: row for row in m["denominators"]}
    everyone = by_name["modelo (selección anidada)"]
    everyone_rule = by_name["regla (selección anidada)"]
    early, nested, ops = m["early_delay"], m["nested"], m["operative"]
    rule, gps, trend = m["heuristic"], m["gps_comparison"], m["trend"][-1]
    gap = m["uncertainty"]["nested_vs_rule"]
    delta = m["uncertainty"]["gps_same_model"]
    capacity = {round(p["fraction"], 2): p for p in m["capacity"]}
    gap_note = "" if gap["low"] > 0.001 else " (el límite inferior toca cero: no es concluyente)"
    only = m["diagnostics"]["gps_only"]
    folds = len(m["development_cutoffs"]) + len(m["test_cutoffs"])
    data = m["data"]
    gps_clear = delta["low"] > 0
    gps_text = (
        "El GPS mejora el resultado con intervalo por encima de cero."
        if gps_clear
        else "El aporte del GPS no es concluyente: el intervalo incluye el cero."
    )
    operative_name = "pagos + GPS" if m["selected"]["feature_set"] == "pagos_gps" else "solo pagos"
    provisional = (
        "Resultados provisionales: etiquetas reconstruidas desde la planilla"
        if m["label_source"] != "oficial"
        else "Etiquetas oficiales"
    )
    real = m["source"] == "real"
    value_cases = nested["model"]["recall_at_20"] * (trend["expected_new_defaults"] or 0)
    rule_cases = nested["rule"]["recall_at_20"] * (trend["expected_new_defaults"] or 0)

    def row(name, scores, mark=False):
        return (
            f"<tr class='{'us' if mark else ''}'><td>{html.escape(name)}</td>"
            f"<td>{pct(scores['development']['recall_at_20'])}</td>"
            f"<td>{pct(scores['test']['recall_at_20'])}</td>"
            f"<td>{pct(scores['all']['recall_at_20']) if scores.get('all') else '—'}</td>"
            f"<td>{scores['test']['brier']:.4f}</td></tr>"
        )

    quota_rows, quota_gps, quota_title = "", "", ""
    if quotas:
        table = {(r["model"], r["feature_set"]): r for r in quotas["tabla"]}
        chosen = quotas["seleccionado"]
        pair = quotas["gps_mismo_modelo"]
        interval = quotas["gps_mejora_intervalo_95_todos_los_cortes"]

        def qrow(name, scores, mark=False):
            return (
                f"<tr class='{'us' if mark else ''}'><td>{html.escape(name)}</td>"
                f"<td>{pct(scores['development']['recall_at_20'])}</td>"
                f"<td>{pct(scores['test']['recall_at_20'])}</td><td>—</td>"
                f"<td>{scores['test']['brier']:.4f}</td></tr>"
            )

        quota_rows = (
            "<tr><td colspan='5' style='background:#f1f5fb'><b>Entregable 2 · por cuota "
            "(regla oficial del 30 nov)</b></td></tr>"
            + qrow("Cuota · regla tradicional", quotas["regla_tradicional"])
            + qrow("Cuota · mismo modelo, solo pagos", pair["pagos"])
            + qrow("Cuota · mismo modelo, pagos + GPS", pair["pagos_gps"])
            + qrow(
                f"Cuota · operativo ({chosen['modelo']}, {chosen['variables']})",
                table[chosen["modelo"], chosen["variables"]],
                True,
            )
        )
        top = table[chosen["modelo"], chosen["variables"]]["test"]["recall_at_20"]
        base = quotas["regla_tradicional"]["test"]["recall_at_20"]
        quota_title = f" · por cuota {pct(top, 0)} (regla {pct(base, 0)})"
        quota_gps = (
            f" Por cuota: IC 95% {pp(interval['low'])} a {pp(interval['high'])}"
            f"{' (incluye el cero)' if interval['low'] <= 0 <= interval['high'] else ''}. "
            "Ranking, ensamble y modelo por semana no superaron al estable con datos de desarrollo."
        )
    slides = [
        f"""<section class="dark"><div class="eyebrow">1 · Problema y oportunidad</div>
<h1>Cobranzas llega tarde: actúa cuando el atraso ya ocurrió</h1>
<p style="max-width:900px">Millennium financia en leasing la herramienta de trabajo de
conductores. El reto: anticipar qué contratos llegarán a <b>7 o más días de atraso en las
próximas 2 semanas</b> y qué debe hacer cobranzas con cada caso.</p>
<div class="grid three" style="margin-top:36px">
<div class="card"><div class="big">{trend['contracts']}</div><p>contratos en el corte del
{m['cutoff']}</p></div>
<div class="card"><div class="big orange">{trend['early_overdue']}</div><p>con atraso de 1 a 6
días: todavía se puede prevenir</p></div>
<div class="card"><div class="big orange">{trend['in_default']}</div><p>ya en 7+ días: requieren
gestión de mora, no una alerta</p></div></div>
<p style="margin-top:30px">Usuario: el gestor de cobranzas. Necesita saber <b>a quién</b>,
<b>por qué</b> y <b>qué hacer hoy</b>, con una capacidad limitada.</p></section>""",
        f"""<section><div class="eyebrow">2 · Solución</div>
<h1>Millennium Copilot: de los datos a una gestión que una persona aprueba</h1>
<div class="grid two" style="grid-template-columns:1.35fr 1fr">
<div>{picture(shots, '06.png')}<p class="note">Plan de cobranza · demostración
con datos sintéticos.</p></div>
<div><ul><li><b>Predice sobre datos nuevos</b>: un contrato o un archivo, con validación, vista
previa y confirmación. Sin reentrenar y sin inventar lo que falta.</li>
<li><b>Planifica</b> según la capacidad del equipo: 1–6 días, preventivo, mora y revisión
técnica.</li><li><b>Explica</b> cada caso con evidencia, incertidumbre y calidad de datos.</li>
<li><b>Registra</b> la decisión humana. No contacta, no sanciona, no bloquea.</li>
<li><b>Exporta</b> CSV oficial, ranking, alertas e informe ejecutivo.</li></ul></div></div>
</section>""",
        f"""<section><div class="eyebrow">3 · Datos y metodología</div>
<h1>Solo información anterior al corte, validada hacia adelante</h1>
<div class="flow"><div>Cuotas y pagos<br><b>{data['installments']:,}</b> cuotas</div><span>→</span>
<div>GPS agregado por día<br><b>{data['gps_vehicle_days']:,}</b> días-vehículo, sin
ubicaciones</div><span>→</span><div>Variables al corte<br>pagos y uso del vehículo</div>
<span>→</span><div>Validación temporal<br>{folds} cortes semanales, 14 días</div><span>→</span>
<div>Ranking + motivo<br>+ acción</div></div>
<div class="grid three">
<div class="card"><h3>Sin fuga temporal</h3><ul><li>Pagos y GPS estrictamente anteriores al
corte.</li><li>Se entrena solo con horizontes ya concluidos.</li><li>Una refinanciación solo
se usa cuando ya era visible.</li></ul></div>
<div class="card"><h3>Sin señal ≠ inactivo</h3><ul><li>Un día sin reportes queda como
faltante, nunca 0 km.</li><li>La cobertura es una variable aparte.</li><li>No se usa la
ignición.</li></ul></div>
<div class="card"><h3>Muestra</h3><ul><li>{data['contracts']} contratos,
{data['labeled_rows']:,} filas semanales etiquetadas.</li><li>{data['positives']} nuevos
atrasos.</li><li>{provisional}.</li></ul></div></div>
<p class="note" style="margin-top:20px">Candidatos: regresión logística, Random Forest, Extra
Trees, HistGradientBoosting, CatBoost, LightGBM, XGBoost y ensamble; Optuna solo sobre cortes de
desarrollo. Segunda ronda: especialistas por segmento, ranking directo, anomalías GPS e
interacciones; {experiments} configuraciones nuevas, ninguna superó la regla de aceptación.
Entrenamiento local en CPU.</p></section>""",
        f"""<section><div class="eyebrow">4 · Resultados comparativos</div>
<h1 class="s4">Del 20% marcado, {pct(nested['model']['recall_at_20'], 0)} de los nuevos
atrasos quedó dentro (regla simple: {pct(nested['rule']['recall_at_20'], 0)}){quota_title}</h1>
<table class="tight"><tr><th>Estrategia · Recall@20%</th><th>Desarrollo</th>
<th>Prueba*</th><th>Todos</th><th>Brier*</th></tr>
{row('Regla por atraso actual', rule)}{row('Mismo modelo · solo pagos', gps['pagos'])}
{row('Mismo modelo · pagos + GPS', gps['pagos_gps'])}
<tr><td>Solo GPS (diagnóstico)</td><td>{pct(only['development']['recall_at_20'])}</td>
<td>{pct(only['test']['recall_at_20'])}</td><td>—</td><td>{only['test']['brier']:.4f}</td></tr>
{row(f"Modelo operativo ({operative_name})", ops, True)}{quota_rows}</table>
<div class="grid two" style="margin-top:10px">
<div class="card"><h3>Frente a la regla (cifra del título)</h3><p>Modelo elegido solo con el
pasado, {nested['cutoffs']} cortes y {nested['model']['positives']} atrasos:
{pct(nested['model']['recall_at_20'])} frente a {pct(nested['rule']['recall_at_20'])}; IC 95%
por contrato {pp(gap['low'])} a {pp(gap['high'])}{gap_note}. «Todos» incluye cortes usados al
optimizar.</p></div>
<div class="card"><h3>¿Aporta el GPS?</h3><p>{gps_text} Mismo modelo, todos los cortes:
{pp(gps['pagos_gps']['all']['recall_at_20'] - gps['pagos']['all']['recall_at_20'])}
(IC 95% {pp(delta['low'])} a {pp(delta['high'])}).{quota_gps}</p></div></div>
<p class="note" style="margin-top:10px">*Los cortes de prueba ya se habían examinado: no son una
evaluación final independiente. El 20% se calcula sobre contratos prevenibles; si la regla oficial
usa toda la cartera, el cupo crece y el modelo (selección anidada) alcanzaría
{pct(everyone['all_contracts'], 0)} frente a {pct(everyone_rule['all_contracts'], 0)} de la
regla.</p></section>""",
        f"""<section><div class="eyebrow">5 · Agente de IA</div>
<h1>Un asistente de cobranza con herramientas, evidencia y límites</h1>
<div class="grid two" style="grid-template-columns:1.35fr 1fr">
<div>{picture(shots, '08.png')}<p class="note">Demostración con datos sintéticos.</p></div>
<div><ul><li><b>20 herramientas</b> de solo lectura: priorizar, planificar por capacidad
(una gestión por cliente, con calendario),
comparar contratos y escenarios, explicar, detectar datos insuficientes, informar.</li>
<li><b>Modelo local</b> ({agent['engine']}) que elige herramientas: en {agent['cases']} casos de
prueba redactó {agent['answered_by_model']}; en el resto actuaron reglas, indicándolo.</li>
<li><b>Cifras verificadas</b>: se descarta la respuesta con números que no salen de las
herramientas. Un modelo pequeño aún puede interpretarlas mal: la evidencia queda a la vista.</li>
<li>Rechaza sanciones, datos personales y preguntas fuera de alcance. Nada sale del
equipo.</li></ul></div></div></section>""",
        f"""<section><div class="eyebrow">6 · Impacto y viabilidad</div>
<h1>Actuar desde el primer día de atraso: {early['relative_risk']:.0f} veces más riesgo</h1>
<div class="grid three">
<div class="card"><div class="big orange">{pct(early['rate_late'], 0)}</div><p>de contratos con
1–6 días llegó a 7+ (al día: {pct(early['rate_current'])}). Asociación, no causa.</p></div>
<div class="card"><div class="big">{pct(early['share_of_new_defaults'], 0)}</div><p>de los
nuevos atrasos sale de ese grupo, que es {pct(early['share_of_rows'], 0)} de los contratos
evaluados.</p></div>
<div class="card"><div class="big">{value_cases:.0f} vs {rule_cases:.0f}</div><p>atrasos
alcanzados por ciclo (estimación) priorizando el 20%, frente a la regla.</p></div></div>
<div class="grid two" style="margin-top:20px">
<div class="card"><h3>Capacidad (validación) · modelo / regla</h3><p>10%:
{pct(capacity[0.1]['model'], 0)} / {pct(capacity[0.1]['rule'], 0)} · 20%:
{pct(capacity[0.2]['model'], 0)} / {pct(capacity[0.2]['rule'], 0)} · 30%:
{pct(capacity[0.3]['model'], 0)} / {pct(capacity[0.3]['rule'], 0)}. La ventaja está en la
capacidad limitada.</p><h3 style="margin-top:14px">Valor
(supuestos editables)</h3><p>neto = alcanzados × efectividad × monto − gestiones × costo. La
app calcula la efectividad mínima para recuperar el costo.</p></div>
<div class="card"><h3>Viabilidad</h3><ul><li>CPU de una laptop; sin APIs de pago ni
nube.</li><li>Carga semanal de archivos y predicción sin reentrenar; reentrenamiento con un
comando.</li><li>Piloto de 6 semanas con asignación al azar para medir atrasos evitados.</li>
<li>Antes de producción: estados semanales oficiales, autenticación, base de datos y
monitoreo.</li></ul></div></div></section>""",
        f"""<section class="dark"><div class="eyebrow">7 · Diferenciación y cierre</div>
<h1>No es un tablero con chat: es una cola de trabajo verificable</h1>
<div class="grid two" style="margin-top:10px">
<div class="card"><h3>Lo que nos distingue</h3><ul><li>Evidencia con intervalos y límites
declarados, incluido lo que el GPS <i>no</i> demuestra.</li><li>Refinanciaciones y señal
faltante tratadas sin mirar el futuro.</li><li>Humano en control y política configurable ante
cambios de reglas.</li><li>Reproducible: un comando para entrenar y otro para
iniciar.</li></ul></div>
<div class="card"><h3>Siguiente paso con Millennium</h3><ul><li>Confirmar estados_semanales y
tratamiento de la mora vigente.</li><li>Piloto con grupo de control sobre atrasos de 1–6
días.</li><li>Sumar semanas de GPS para decidir su aporte.</li></ul></div></div>
<p style="margin-top:36px;font-size:26px"><b>Anticipar, explicar y acompañar:</b> que el
vehículo siga trabajando y la cuota se siga pagando.</p>
<p class="note" style="margin-top:14px">{provisional}. Licencia MIT.</p></section>""",
    ]
    footer = "Datos reales agregados · confidencial" if real else "Datos sintéticos"
    if m["label_source"] != "oficial":
        footer = f"Resultados provisionales · {footer}"
    pages = [
        page.replace(
            "</section>",
            f"<div class='foot'><span>Millennium Copilot · HACK[CIS] UNI 2026</span>"
            f"<span>{footer} · {number}/7</span></div></section>",
        )
        for number, page in enumerate(slides, 1)
    ]
    return f"<!doctype html><meta charset='utf-8'><style>{CSS}</style>{''.join(pages)}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--metricas", required=True)
    parser.add_argument("--capturas", required=True)
    parser.add_argument("--salida", required=True)
    parser.add_argument("--cuotas", help="cuotas_metrics.json (resultados por cuota)")
    arguments = parser.parse_args()
    metrics = json.loads(Path(arguments.metricas).read_text(encoding="utf-8"))
    output = Path(arguments.salida)
    output.parent.mkdir(parents=True, exist_ok=True)
    extra = Path(arguments.metricas).parent
    quotas = None
    if arguments.cuotas:
        quotas = json.loads(Path(arguments.cuotas).read_text(encoding="utf-8"))
    document = build(metrics, Path(arguments.capturas), extra, quotas)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 720})
        page.set_content(document, wait_until="load")
        # Aviso si alguna lámina desborda su caja.
        overflow = page.evaluate(
            "[...document.querySelectorAll('section')].map((s, i) => "
            "[...s.children].some(c => !c.classList.contains('foot') && "
            "c.getBoundingClientRect().bottom > s.getBoundingClientRect().bottom - 30) "
            "? i + 1 : 0).filter(Boolean)"
        )
        page.pdf(path=str(output), width="1280px", height="720px", print_background=True)
        for number, section in enumerate(page.query_selector_all("section"), 1):
            section.screenshot(path=str(output.parent / f"lamina_{number}.png"))
        browser.close()
    print(f"PDF: {output} | láminas con desborde: {overflow or 'ninguna'}")


if __name__ == "__main__":
    main()
