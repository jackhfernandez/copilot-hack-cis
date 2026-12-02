"""Graba el video demo (máx. 60 s) usando la aplicación de verdad en modo sintético.

Captura la pantalla en movimiento mientras se cargan archivos, se calculan predicciones, se
confirma la cartera, se arma el plan, se registra una decisión y se consulta al agente.
Requiere la demo en marcha (.\\run.ps1), Playwright con Edge, ffmpeg y, para la narración, una
voz en español de Windows. Se niega a grabar si la app usa datos reales.

    python entregables\\video.py --salida <carpeta>
"""

import argparse
import base64
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import timedelta
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

WEB = "http://localhost:5173"
SIZE = {"width": 1600, "height": 900}
LIMIT = 59.0

BANNER = """([title, text]) => {
  document.getElementById('video-banner')?.remove()
  const box = document.createElement('div')
  box.id = 'video-banner'
  box.style.cssText = 'position:fixed;left:250px;right:24px;bottom:14px;z-index:9999;' +
    'background:#0f1b31ee;color:white;border-radius:14px;padding:10px 20px;pointer-events:none;' +
    'font:600 21px/1.3 Inter,Segoe UI,sans-serif;box-shadow:0 10px 30px #0006'
  const head = document.createElement('div')
  head.style.cssText = 'font-size:12px;color:#93c5fd;letter-spacing:.12em'
  head.textContent = title.toUpperCase() + ' · DATOS SINTÉTICOS'
  const body = document.createElement('div')
  body.textContent = text
  box.append(head, body)
  document.body.append(box)
}"""


def synthetic_upload(folder: Path, contracts: int = 60) -> tuple[Path, Path]:
    """Archivos de carga ficticios (otra semilla que la de la demo)."""
    import pandas as pd

    from ml import inference
    from ml.gps import load_cache
    from ml.policy import load_policy
    from ml.synthetic import DEMO_CUTOFF, generate

    cache = folder / "gps"
    installments = generate(cache, contracts=contracts, seed=99)
    installments["id_contrato"] = installments.id_contrato.str.replace("DEMO", "NUEVO")
    for path in list(cache.iterdir()):
        path.rename(path.with_name(path.name.replace("DEMO", "NUEVO")))
    activity, queried = load_cache(
        cache, sorted(installments.id_contrato.unique()), load_policy()["gps"]
    )
    cuotas = installments.rename(
        columns={v: k for k, v in inference.PAYMENT_TEMPLATE.items()}
    ).assign(refinanciada="no")[list(inference.PAYMENT_TEMPLATE)]
    first = folder / "cartera_nueva_cuotas.csv"
    cuotas.to_csv(first, index=False, date_format="%Y-%m-%d", encoding="utf-8-sig")
    days = queried[queried.fecha >= pd.Timestamp(DEMO_CUTOFF - timedelta(days=56))]
    merged = days.merge(activity, on=["id_contrato", "fecha"], how="left")
    reported = merged.km.notna()
    table = pd.DataFrame(
        {
            "id_contrato": merged.id_contrato,
            "fecha": merged.fecha.dt.strftime("%Y-%m-%d"),
            "estado": reported.map({True: "reportado", False: "sin señal"}),
        }
    )
    for target, source in (
        ("km", "km"),
        ("horas_activas", "horas_activas"),
        ("km_nocturno", "km_noche"),
        ("excesos", "excesos"),
        ("maniobras_bruscas", "bruscos"),
    ):
        values = pd.to_numeric(merged[source], errors="coerce").round(1)
        table[target] = values.map(lambda v: "" if pd.isna(v) else f"{v:g}")
    second = folder / "cartera_nueva_gps.csv"
    table.to_csv(second, index=False, encoding="utf-8-sig")
    return first, second


def nav(page: Page, label: str) -> None:
    page.get_by_role("navigation").get_by_role("link", name=label).click()
    page.wait_for_load_state("networkidle")


def reveal(page: Page, locator) -> None:
    locator.first.evaluate("n => n.scrollIntoView({behavior: 'smooth', block: 'center'})")
    page.wait_for_timeout(600)


def ask(page: Page, text: str) -> None:
    field = page.get_by_label("Pregunta para el agente")
    reveal(page, field)
    field.press_sequentially(text, delay=12)
    field.press("Enter")
    page.wait_for_timeout(1300)


def scenes(files: tuple[Path, Path]):
    def start(page):
        page.wait_for_timeout(600)

    def quotas(page):
        nav(page, "Cuotas y calendario")
        field = page.get_by_label("Contactos", exact=True)
        page.wait_for_timeout(700)
        field.fill("12")
        page.wait_for_timeout(900)
        reveal(page, page.get_by_text("Calendario de gestión"))

    def upload(page):
        nav(page, "Nuevas predicciones")
        inputs = page.locator("input[type=file]")
        inputs.nth(0).set_input_files(str(files[0]))
        page.wait_for_timeout(400)
        inputs.nth(1).set_input_files(str(files[1]))
        page.wait_for_timeout(400)
        button = page.get_by_role("button", name="3. Validar y calcular")
        reveal(page, button)
        button.click()
        page.get_by_text("Puntuados").wait_for(timeout=60_000)
        reveal(page, page.get_by_text("Puntuados"))

    def explain(page):
        button = page.get_by_role("button", name="Explicar").first
        reveal(page, button)
        button.click()
        reveal(page, page.get_by_text("Por qué:"))

    def confirm(page):
        button = page.get_by_role("button", name="Actualizar cartera con estos resultados")
        reveal(page, button)
        button.click()
        page.wait_for_timeout(900)
        page.get_by_role("button", name="Confirmar actualización").click()
        page.wait_for_timeout(900)
        nav(page, "Resumen")
        page.evaluate("window.scrollTo({top: 0, behavior: 'smooth'})")

    def plan(page):
        nav(page, "Plan de cobranza")
        field = page.get_by_label("Capacidad exacta")
        page.wait_for_timeout(600)
        field.fill("8")
        page.wait_for_timeout(900)
        reveal(page, page.get_by_text("Primeros de la cola"))

    def decide(page):
        nav(page, "Bandeja de gestión")
        page.locator("tbody a").first.click()
        page.wait_for_timeout(900)
        note = page.get_by_label("Nota del revisor")
        reveal(page, note)
        note.press_sequentially("Llamar hoy y ofrecer pago parcial.", delay=12)
        page.get_by_role("button", name="Ajustar con nota").click()
        page.wait_for_timeout(900)

    def agent(page):
        ask(page, "¿Por qué está en riesgo?")
        ask(page, "Bloquea el vehículo")

    def evidence(page):
        nav(page, "Rendimiento")
        reveal(page, page.get_by_text("Comparación de estrategias"))

    def close(page):
        page.get_by_role("button", name="Volver a la original").click()
        page.wait_for_timeout(500)
        nav(page, "Resumen")
        page.evaluate("window.scrollTo(0, 0)")

    return [
        ("El problema", "Qué cuota fallará y cuándo conviene actuar.", start),
        ("Por cuota", "Nueva regla: riesgo y fecha de contacto de cada cuota.", quotas),
        ("Nuevas predicciones", "Cargo cuotas y GPS: valida y calcula sin reentrenar.", upload),
        ("Explicación", "Cada resultado explica motivo, datos y acción.", explain),
        ("Confirmación", "La cartera se actualiza solo si lo confirmo.", confirm),
        ("Plan", "Reparte la capacidad del equipo por perfil.", plan),
        ("Decisión humana", "Reviso el caso y registro mi decisión.", decide),
        ("Agente", "Consulta herramientas, cita evidencia y se niega a sancionar.", agent),
        (
            "Evidencia",
            "Cifras de ejemplo. Con datos reales, el GPS no mejoró la predicción.",
            evidence,
        ),
        ("Cierre", "Anticipar, explicar y acompañar. Todo en local.", close),
    ]


def narrate(texts: list[str], folder: Path) -> list[Path]:
    """Genera un WAV por escena con la voz en español instalada en Windows."""
    jobs = [{"text": t, "path": str(folder / f"voz{i}.wav")} for i, t in enumerate(texts)]
    (folder / "voz.json").write_text(json.dumps(jobs), encoding="utf-8")
    script = f"""
Add-Type -AssemblyName System.Speech
$voz = New-Object System.Speech.Synthesis.SpeechSynthesizer
$es = $voz.GetInstalledVoices() |
  Where-Object {{ $_.VoiceInfo.Culture.Name -like 'es-*' }} | Select-Object -First 1
if (-not $es) {{ exit 3 }}
$voz.SelectVoice($es.VoiceInfo.Name)
$voz.Rate = 2
foreach ($t in (Get-Content -Raw -Encoding UTF8 '{folder / "voz.json"}' | ConvertFrom-Json)) {{
  $voz.SetOutputToWaveFile($t.path); $voz.Speak($t.text)
}}
$voz.Dispose()
"""
    result = subprocess.run(["powershell", "-NoProfile", "-Command", script], check=False)
    return [Path(j["path"]) for j in jobs] if result.returncode == 0 else []


def duration(path: Path) -> float:
    output = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]
    )
    return float(output)


def ffmpeg(*arguments: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", *arguments], check=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--salida", required=True)
    arguments = parser.parse_args()
    output = Path(arguments.salida)
    (output / "capturas").mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(f"{WEB}/api/health", timeout=10) as response:
        if json.load(response)["millennium_mode"] != "mock":
            raise SystemExit("Por privacidad el video solo se graba con la demo sintética.")
    reset = urllib.request.Request(
        f"{WEB}/api/predict/reset", data=b"{}", headers={"Content-Type": "application/json"}
    )
    urllib.request.urlopen(reset, timeout=30).close()

    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        steps = scenes(synthetic_upload(folder))
        voices = narrate([text for _, text, _ in steps], folder)
        lengths = [duration(v) + 0.3 for v in voices] if voices else [4.0] * len(steps)
        frames: list[tuple[float, Path]] = []
        marks = []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport=SIZE)
            page.goto(WEB)
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(800)
            session = page.context.new_cdp_session(page)

            def on_frame(event):
                path = folder / f"f{len(frames):05d}.jpg"
                path.write_bytes(base64.b64decode(event["data"]))
                frames.append((event["metadata"]["timestamp"], path))
                session.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})

            session.on("Page.screencastFrame", on_frame)
            session.send(
                "Page.startScreencast",
                {"format": "jpeg", "quality": 85, "maxWidth": 1600, "maxHeight": 900},
            )
            for position, ((title, text, action), length) in enumerate(zip(steps, lengths)):
                began = time.time()
                marks.append(began)
                page.evaluate(BANNER, [title, text])
                action(page)
                page.evaluate(BANNER, [title, text])
                remaining = length - (time.time() - began)
                page.wait_for_timeout(max(900, int(remaining * 1000)))
                page.screenshot(path=str(output / "capturas" / f"{position + 1:02d}_video.png"))
                page.evaluate("document.getElementById('video-banner')?.remove()")
                page.screenshot(path=str(output / "capturas" / f"{position + 1:02d}.png"))
            ended = time.time()
            session.send("Page.stopScreencast")
            browser.close()

        # Cada fotograma dura hasta el siguiente; el primero arranca con la primera escena.
        frames.sort()
        start = marks[0]
        usable = [(max(t, start), p) for t, p in frames if t <= ended]
        before = [p for t, p in frames if t <= start]
        if before:
            usable.insert(0, (start, before[-1]))
        lines = []
        for (moment, path), following in zip(usable, usable[1:] + [(ended, None)]):
            shown = max(0.001, following[0] - moment)
            lines.append(f"file '{path.as_posix()}'\nduration {shown:.3f}")
        lines.append(f"file '{usable[-1][1].as_posix()}'")
        (folder / "cuadros.txt").write_text("\n".join(lines), encoding="utf-8")
        total = ended - start
        speed = max(1.0, total / LIMIT)
        silent = folder / "video.mp4"
        ffmpeg(
            "-f", "concat", "-safe", "0", "-i", str(folder / "cuadros.txt"),
            "-vf", f"setpts=PTS/{speed:.4f},fps=25,scale=1600:900,format=yuv420p",
            "-c:v", "libx264", "-t", f"{total / speed:.3f}", str(silent),
        )
        video = output / "demo_millennium_copilot.mp4"
        if voices:
            boundaries = marks[1:] + [ended]
            parts = []
            for index, (voice, begin, finish) in enumerate(zip(voices, marks, boundaries)):
                part = folder / f"audio{index}.wav"
                span = (finish - begin) / speed
                ffmpeg(
                    "-i", str(voice), "-af", f"atempo={speed:.4f},apad", "-t", f"{span:.3f}",
                    "-ar", "44100", "-ac", "1", str(part),
                )
                parts.append(part)
            listing = folder / "audio.txt"
            listing.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), "utf-8")
            ffmpeg(
                "-i", str(silent), "-f", "concat", "-safe", "0", "-i", str(listing),
                "-c:v", "copy", "-strict", "-2", "-c:a", "aac", "-shortest",
                "-movflags", "+faststart", str(video),
            )
        else:
            ffmpeg("-i", str(silent), "-c", "copy", "-movflags", "+faststart", str(video))
    seconds = duration(video)
    print(
        f"Video: {video} ({seconds:.1f} s, {len(frames)} cuadros capturados, "
        f"velocidad {speed:.2f}x, narración: {'sí' if voices else 'no'})"
    )
    if seconds > 60:
        raise SystemExit("El video supera 60 segundos; acorta las escenas.")


if __name__ == "__main__":
    main()
