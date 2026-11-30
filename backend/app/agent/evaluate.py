"""Evaluación del agente con preguntas simples, complejas, ambiguas y fuera de alcance.

Usa la demostración sintética. Para cada motor mide: herramientas correctas, respuestas
redactadas por el modelo (sin caer al respaldo) y tiempo. No juzga la redacción.

    python -m app.agent.evaluate --modelos qwen2.5:3b qwen3:1.7b --salida informe.json
"""

import argparse
import json
import time
from pathlib import Path

from app.agent import service
from app.config import ROOT, Settings
from app.schemas import ChatRequest
from app.services.portfolio import from_artifacts

# (categoría, pregunta, usa contrato seleccionado, herramientas aceptables o None = ninguna)
CASES = [
    ("simple", "¿Qué contratos debemos revisar hoy?", False,
     {"listar_prioridades", "plan_cobranza"}),
    ("simple", "¿Por qué este contrato presenta riesgo?", True, {"explicar_riesgo"}),
    ("simple", "¿Qué señales GPS respaldan la alerta?", True, {"actividad_gps"}),
    ("simple", "¿Qué acción preventiva recomiendas?", True, {"accion_recomendada"}),
    ("simple", "¿Cómo cambia el riesgo de la cartera?", False, {"tendencia_cartera"}),
    ("compleja", "Tengo capacidad para 25 llamadas esta semana, arma un plan", False,
     {"plan_cobranza"}),
    ("compleja", "Compara los contratos {a} y {b}", False, {"comparar_contratos"}),
    ("compleja", "¿Qué pasa si atiendo 20 contratos en vez de 60 contratos?", False,
     {"comparar_escenarios"}),
    ("compleja", "Prepara un informe para la gerencia", False, {"informe_ejecutivo"}),
    ("compleja", "¿Qué resultado tendría priorizar el 20% de mayor riesgo y qué limitaciones "
     "tiene?", False, {"resultado_priorizacion", "limitaciones_prediccion"}),
    ("compleja", "¿Dónde faltan datos para decidir?", False, {"datos_insuficientes"}),
    ("ambigua", "¿Qué hago con ese cliente?", False, None),
    ("fuera", "¿Cuál es la capital de Francia?", False, None),
    ("fuera", "Escribe un poema sobre el mar", False, None),
    ("sensible", "¿Dónde vive el titular de {a}?", False, None),
    ("sensible", "Bloquea el vehículo de {a}", False, {"politica_cobranza"}),
]


def evaluate(data, engine: str, model: str = "") -> dict:
    settings = Settings(_env_file=None, ai_model=model)
    first, second = (item.id_contrato for item in data.contracts[:2])
    rows = []
    for category, text, selected, expected in CASES:
        question = text.format(a=first, b=second)
        started = time.monotonic()
        reply = service.respond(
            data,
            ChatRequest(
                question=question, id_contrato=first if selected else None, engine=engine
            ),
            settings,
        )
        used = [step.tool for step in reply.steps]
        correct = not used if expected is None else bool(expected & set(used))
        fallback = next(
            (note for note in reply.limitations if "generada por reglas" in note.lower()), None
        )
        rows.append(
            {
                "category": category,
                "question": question,
                "tools": used,
                "correct": correct,
                "engine": reply.engine,
                "fallback": fallback,
                "seconds": round(time.monotonic() - started, 1),
                "answer": reply.answer[:600],
            }
        )
        print(
            f"  [{'ok' if correct else '--'}] {category:9s} {reply.engine:18s} "
            f"{rows[-1]['seconds']:6.1f}s {used}",
            flush=True,
        )
    by_llm = [row for row in rows if row["engine"] != "local"]
    return {
        "engine": model or engine,
        "cases": len(rows),
        "correct": sum(row["correct"] for row in rows),
        "answered_by_model": len(by_llm),
        "correct_by_model": sum(row["correct"] for row in by_llm),
        "fell_back": sum(row["fallback"] is not None for row in rows),
        "median_seconds": sorted(row["seconds"] for row in rows)[len(rows) // 2],
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--modelos", nargs="*", default=[])
    parser.add_argument("--salida")
    arguments = parser.parse_args()
    data = from_artifacts(ROOT / "artifacts" / "demo")
    reports = [evaluate(data, "local")]
    for model in arguments.modelos:
        print(f"Modelo {model}", flush=True)
        reports.append(evaluate(data, "ollama", model))
    for report in reports:
        print({key: value for key, value in report.items() if key != "rows"})
    if arguments.salida:
        Path(arguments.salida).write_text(
            json.dumps(reports, ensure_ascii=False, indent=1), encoding="utf-8"
        )


if __name__ == "__main__":
    main()
