"""Reglas de negocio configurables y acciones de cobranza sujetas a revisión humana."""

import json
import os
from functools import lru_cache
from pathlib import Path

from ml.preprocessing import BusinessRules

DEFAULT_POLICY = Path(__file__).resolve().parents[1] / "config" / "politica.json"


@lru_cache
def load_policy(path: str | None = None) -> dict:
    source = Path(path or os.environ.get("MILLENNIUM_POLICY_PATH") or DEFAULT_POLICY)
    return json.loads(source.read_text(encoding="utf-8"))


def business_rules(policy: dict | None = None) -> BusinessRules:
    return BusinessRules(**(policy or load_policy())["reglas"])


def recommend(
    *,
    prioritized: bool,
    days_overdue: int,
    drivers: list[str],
    gps_state: str,
    rules: BusinessRules,
    policy: dict | None = None,
) -> dict:
    """Elige una gestión. Nunca ejecuta nada: una persona debe revisarla.

    `drivers` son los grupos que elevan el riesgo ("pagos", "actividad", "senal").
    """
    policy = policy or load_policy()
    if days_overdue >= rules.delay_days:
        code = "mora_vigente"
    elif prioritized and days_overdue > 0:
        code = "alerta_con_atraso"
    elif prioritized and drivers[:1] == ["actividad"]:
        code = "alerta_actividad"
    elif prioritized:
        code = "alerta_pagos"
    elif gps_state == "sin reportes":
        code = "verificar_gps"
    else:
        code = "seguimiento"
    return {"code": code, **policy["acciones"][code], "requires_human_review": True}
