"""Verificación de cifras: un número en la respuesta del modelo debe venir de una herramienta."""

import json
import re

# Claves cuyos valores entre 0 y 1 son proporciones y se entregan ya como porcentaje.
RATIO = re.compile(
    r"probabilidad|recall|precision|alcance|fraccion|tasa|rate|effectiveness|efectividad_minima"
    r"|low|high|brier_"
)
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
PERCENT = re.compile(r"(\d+(?:[.,]\d+)*) ?%")
# Cifras propias del dominio que no necesitan fuente (umbral, horizonte, priorización).
ALWAYS = {"7", "14", "20", "1", "2", "6", "100"}


def for_model(value, key: str = ""):
    """Copia del resultado con las proporciones escritas como porcentaje (p. ej. «80,9%»)."""
    if isinstance(value, dict):
        return {k: for_model(v, str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [for_model(item, key) for item in value]
    if isinstance(value, float) and -1 <= value <= 1 and RATIO.search(key):
        return f"{value:.1%}".replace(".", ",")
    if isinstance(value, float):
        return round(value, 2)
    return value


def _values(token: str) -> list[float]:
    """Lecturas posibles de un número escrito (coma o punto decimal, separador de miles)."""
    options = set()
    for text in (token.replace(",", "."), token.replace(",", "").replace(".", "")):
        try:
            options.add(float(text))
        except ValueError:
            continue
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", token):
        options.add(float(token.replace(",", "")))
    return list(options)


def unsupported_numbers(answer: str, sources: list) -> list[str]:
    """Números de la respuesta que no aparecen (ni redondeados) en lo consultado."""
    text = json.dumps(sources, ensure_ascii=False, default=str)
    known = [v for token in NUMBER.findall(text) for v in _values(token)]
    missing = []
    # Los marcadores de lista («1.», «2)») no son cifras.
    cleaned = re.sub(r"(?m)^\s*\d{1,2}[.)]\s", "", answer)
    for token in NUMBER.findall(cleaned):
        if token in ALWAYS:
            continue
        decimals = len(re.split(r"[.,]", token)[1]) if re.search(r"[.,]\d{1,2}$", token) else 0
        tolerance = 0.5 * 10**-decimals + 1e-9
        if not any(abs(v - k) <= tolerance for v in _values(token) for k in known):
            missing.append(token)
    # Un porcentaje solo es válido si la fuente lo entregó como porcentaje: evita presentar un
    # conteo (9,9 atrasos) como si fuera 9,9 %.
    shown = [v for token in PERCENT.findall(text) for v in _values(token)]
    for token in PERCENT.findall(cleaned):
        if token in ALWAYS or token in missing:
            continue
        decimals = len(re.split(r"[.,]", token)[1]) if re.search(r"[.,]\d{1,2}$", token) else 0
        tolerance = 0.5 * 10**-decimals + 1e-9
        if not any(abs(v - k) <= tolerance for v in _values(token) for k in shown):
            missing.append(f"{token}%")
    return missing
