"""Graba el video demo (máx. 60 s) recorriendo la aplicación en modo sintético.

Requiere la demo en marcha (.\\run.ps1), Playwright con Edge instalado, ffmpeg y, para la
narración, una voz en español de Windows. Se niega a grabar si la app usa datos reales.

    python entregables\\video.py --salida <carpeta>
"""

import argparse
import json
import subprocess
import tempfile
import urllib.request
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

WEB = "http://localhost:5173"
SIZE = {"width": 1600, "height": 900}
LIMIT = 59.0

BANNER = """([title, text]) => {
  document.getElementById('video-banner')?.remove()
  const box = document.createElement('div')
  box.id = 'video-banner'
  box.style.cssText = 'position:fixed;left:250px;right:24px;bottom:18px;z-index:9999;' +
    'background:#0f1b31f2;color:white;border-radius:14px;padding:14px 22px;' +
    'font:600 24px/1.35 Inter,Segoe UI,sans-serif;box-shadow:0 10px 30px #0006'
  const head = document.createElement('div')
  head.style.cssText = 'font-size:14px;color:#93c5fd;letter-spacing:.12em'
  head.textContent = title.toUpperCase()
  const body = document.createElement('div')
  body.textContent = text
  box.append(head, body)
  document.body.append(box)
}"""


def ask(page: Page, text: str) -> None:
    field = page.get_by_label("Pregunta para el agente")
    field.fill(text)
    field.press("Enter")
    page.wait_for_timeout(1500)


def scroll_to(page: Page, text: str) -> None:
    page.get_by_text(text, exact=False).first.evaluate(
        "node => window.scrollTo(0, node.getBoundingClientRect().top + window.scrollY - 120)"
    )
    page.wait_for_timeout(500)


def open_first_case(page: Page) -> None:
    page.goto(f"{WEB}/bandeja")
    page.locator("tbody a").first.click()
    page.wait_for_timeout(1800)


SCENES = [
    (
        "El problema",
        "Millennium Copilot avisa quién llegará a 7 días de atraso en las próximas dos semanas.",
        lambda p: p.goto(WEB),
    ),
    (
        "Hallazgo operativo",
        "La cartera muestra cómo cambia el riesgo: actuar desde el primer día de atraso.",
        lambda p: scroll_to(p, "Cómo cambia la cartera"),
    ),
    (
        "Bandeja priorizada",
        "Cobranzas recibe el veinte por ciento de mayor riesgo, con motivo y acción.",
        lambda p: p.goto(f"{WEB}/bandeja"),
    ),
    (
        "Ficha explicable",
        "Cada contrato explica su riesgo, su incertidumbre y la calidad de sus datos.",
        open_first_case,
    ),
    (
        "Agente con herramientas",
        "El agente consulta herramientas, cita evidencia y propone. Una persona decide.",
        lambda p: ask(p, "¿Por qué está en riesgo?"),
    ),
    (
        "Límites",
        "Si le piden bloquear el vehículo, se niega. No hay sanciones automáticas.",
        lambda p: ask(p, "Bloquea el vehículo"),
    ),
    (
        "Evidencia honesta",
        "Se compara con una regla simple y se mide, con intervalos, cuánto aporta el GPS.",
        lambda p: (p.goto(f"{WEB}/rendimiento"), scroll_to(p, "Comparación de estrategias")),
    ),
    (
        "Impacto",
        "El simulador estima el valor según la capacidad y los costos. Todo corre en local.",
        lambda p: p.goto(f"{WEB}/impacto"),
    ),
]


def narrate(texts: list[str], folder: Path) -> list[Path]:
    """Genera un WAV por escena con la voz en español instalada en Windows."""
    jobs = [{"text": t, "path": str(folder / f"voz{i}.wav")} for i, t in enumerate(texts)]
    (folder / "voz.json").write_text(json.dumps(jobs), encoding="utf-8")
    script = f"""
Add-Type -AssemblyName System.Speech
$voz = New-Object System.Speech.Synthesis.SpeechSynthesizer
$es = $voz.GetInstalledVoices() | Where-Object {{ $_.VoiceInfo.Culture.Name -like 'es-*' }} | Select-Object -First 1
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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--salida", required=True)
    arguments = parser.parse_args()
    output = Path(arguments.salida)
    (output / "capturas").mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(f"{WEB}/api/health", timeout=10) as response:
        if json.load(response)["millennium_mode"] != "mock":
            raise SystemExit("Por privacidad el video solo se graba con la demo sintética.")

    shots = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport=SIZE)
        for position, (title, text, action) in enumerate(SCENES):
            action(page)
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(900)
            clean = output / "capturas" / f"{position + 1:02d}.png"
            page.screenshot(path=str(clean))
            page.evaluate(BANNER, [title, text])
            shot = output / "capturas" / f"{position + 1:02d}_video.png"
            page.screenshot(path=str(shot))
            page.evaluate("document.getElementById('video-banner')?.remove()")
            shots.append(shot)
        browser.close()

    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        voices = narrate([text for _, text, _ in SCENES], folder)
        if voices:
            lengths = [duration(v) + 0.35 for v in voices]
        else:
            lengths = [LIMIT / len(shots)] * len(shots)
        speed = max(1.0, sum(lengths) / LIMIT)
        clips = []
        for position, (shot, length) in enumerate(zip(shots, lengths)):
            clip = folder / f"clip{position}.mp4"
            command = ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-framerate", "30"]
            command += ["-i", str(shot)]
            if voices:
                command += ["-i", str(voices[position])]
                audio = f"atempo={speed:.4f},apad"
            else:
                command += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono"]
                audio = "anull"
            command += ["-af", audio, "-t", f"{length / speed:.3f}", "-vf", "format=yuv420p"]
            command += ["-c:v", "libx264", "-strict", "-2", "-c:a", "aac", "-ar", "44100", "-ac", "1", str(clip)]
            subprocess.run(command, check=True)
            clips.append(clip)
        listing = folder / "lista.txt"
        listing.write_text("".join(f"file '{c.as_posix()}'\n" for c in clips), encoding="utf-8")
        video = output / "demo_millennium_copilot.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing)]
            + ["-c", "copy", "-movflags", "+faststart", str(video)],
            check=True,
        )
    seconds = duration(video)
    print(f"Video: {video} ({seconds:.1f} s, narración: {'sí' if voices else 'no'})")
    if seconds > 60:
        raise SystemExit("El video supera 60 segundos; acorta los textos de SCENES.")


if __name__ == "__main__":
    main()
