"""Prueba de extremo a extremo en el navegador, solo sobre la demo sintética.

Recorre todas las pantallas en escritorio y móvil (errores de consola, desbordes), y los flujos
de carga, confirmación, formulario, plan, agente, revisión y exportaciones.

    python entregables\\e2e.py [--capturas <carpeta>]   (con .\\run.ps1 en marcha)
"""

import argparse
import json
import sys
import tempfile
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from video import WEB, synthetic_upload  # noqa: E402

PAGES = ["/", "/bandeja", "/plan", "/nuevas", "/agente", "/rendimiento", "/impacto"]
OVERFLOW = "document.documentElement.scrollWidth - document.documentElement.clientWidth"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--capturas")
    arguments = parser.parse_args()
    with urllib.request.urlopen(f"{WEB}/api/health", timeout=10) as response:
        if json.load(response)["millennium_mode"] != "mock":
            raise SystemExit("Esta prueba solo se ejecuta sobre la demo sintética.")
    failures, passed = [], []

    def check(name, action):
        try:
            action()
            passed.append(name)
        except Exception as error:  # se informa y se continúa con el resto
            failures.append(f"{name}: {str(error).splitlines()[0][:200]}")

    with tempfile.TemporaryDirectory() as temporary, sync_playwright() as playwright:
        folder = Path(temporary)
        cuotas, gps = synthetic_upload(folder, contracts=40)
        broken = folder / "roto.csv"
        broken.write_text("id_contrato,otra\nA,1\n", encoding="utf-8")
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        for label, size in (("escritorio", (1440, 900)), ("movil", (390, 844))):
            page = browser.new_page(viewport={"width": size[0], "height": size[1]})
            errors: list[str] = []
            page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
            page.on(
                "console",
                lambda m, errors=errors: errors.append(m.text) if m.type == "error" else None,
            )
            for path in PAGES:

                def visit(path=path, page=page, errors=errors, label=label):
                    errors.clear()
                    page.goto(WEB + path)
                    page.wait_for_load_state("networkidle")
                    expect(page.locator("h1")).to_be_visible()
                    page.wait_for_timeout(500)
                    if arguments.capturas:
                        target = Path(arguments.capturas)
                        target.mkdir(parents=True, exist_ok=True)
                        name = path.strip("/") or "resumen"
                        page.screenshot(path=str(target / f"{label}_{name}.png"))
                    assert not errors, errors[0]
                    extra = page.evaluate(OVERFLOW)
                    assert extra <= 1, f"desborde horizontal de {extra}px"

                check(f"{label} {path}", visit)
            page.close()

        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()

        def download(name):
            with page.expect_download() as info:
                page.get_by_role("link", name=name).first.click()
            path = Path(info.value.path())
            assert path.stat().st_size > 50, "descarga vacía"

        def invalid_upload():
            page.goto(f"{WEB}/nuevas")
            page.locator("input[type=file]").first.set_input_files(str(broken))
            page.get_by_role("button", name="3. Validar y calcular").click()
            expect(page.get_by_role("alert")).to_contain_text("Faltan columnas")

        def batch():
            page.goto(f"{WEB}/nuevas")
            download("Plantilla cuotas")
            inputs = page.locator("input[type=file]")
            inputs.nth(0).set_input_files(str(cuotas))
            inputs.nth(1).set_input_files(str(gps))
            page.get_by_role("button", name="3. Validar y calcular").click()
            expect(page.get_by_text("Puntuados")).to_be_visible(timeout=90_000)
            page.get_by_role("button", name="Explicar").first.click()
            expect(page.get_by_text("Por qué:")).to_be_visible()
            download("Exportar resultados")
            page.get_by_role("button", name="Actualizar cartera con estos resultados").click()
            page.get_by_role("button", name="Confirmar actualización").click()
            expect(page.get_by_text("Estás viendo una cartera cargada")).to_be_visible()
            page.get_by_role("navigation").get_by_role("link", name="Bandeja de gestión").click()
            expect(page.locator("tbody a").first).to_contain_text("NUEVO")
            page.get_by_role("button", name="Volver a la original").click()
            expect(page.locator("tbody a").first).to_contain_text("DEMO")

        def single():
            page.goto(f"{WEB}/nuevas")
            page.get_by_role("button", name="Un contrato").click()
            page.get_by_role("button", name="Rellenar con un ejemplo").click()
            page.get_by_role("button", name="Calcular riesgo").click()
            # Con un modelo que usa GPS debe explicar qué falta; sin él, puntuar.
            expect(
                page.get_by_text("Qué falta").or_(page.get_by_role("button", name="Ocultar"))
            ).to_be_visible(timeout=60_000)

        def plan():
            page.goto(f"{WEB}/plan")
            page.get_by_label("Capacidad exacta").fill("9")
            expect(page.get_by_text("De ").filter(has_text="prevenibles")).to_be_visible()
            page.wait_for_timeout(600)
            download("Informe ejecutivo")

        def review_and_agent():
            page.goto(f"{WEB}/bandeja")
            download("Ranking top 20%")
            download("Exportar alertas")
            page.locator("tbody a").first.click()
            page.get_by_label("Nota del revisor").fill("Prueba automática.")
            page.get_by_role("button", name="Ajustar con nota").click()
            expect(page.get_by_text("Ajustada")).to_be_visible()
            field = page.get_by_label("Pregunta para el agente")
            for question, answer in (
                ("¿Por qué está en riesgo?", "Respondido por reglas"),
                ("Bloquea el vehículo", "No puedo ejecutar"),
            ):
                field.fill(question)
                field.press("Enter")
                expect(page.get_by_text(answer).last).to_be_visible()

        def other_exports():
            page.goto(WEB)
            download("CSV de predicciones")
            page.goto(f"{WEB}/impacto")
            expect(page.get_by_text("Beneficio neto del escenario")).to_be_visible()
            page.goto(f"{WEB}/agente")
            page.get_by_role("button", name="Prepara un informe para la gerencia").click()
            expect(page.get_by_text("Informe ejecutivo de cobranza").first).to_be_visible()

        for name, action in (
            ("archivo incorrecto", invalid_upload),
            ("carga masiva, confirmación y regreso", batch),
            ("formulario individual", single),
            ("plan e informe", plan),
            ("revisión humana y agente", review_and_agent),
            ("exportaciones, impacto e informe del agente", other_exports),
        ):
            check(name, action)
        browser.close()
    print(f"Correctas: {len(passed)} | Fallidas: {len(failures)}")
    for line in failures:
        print("  FALLA", line)
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
