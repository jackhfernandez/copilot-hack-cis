"""Riesgo por cuota: lectura del resultado del pipeline y plan de cobranza por capacidad."""

import json
from collections import defaultdict
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from app.schemas import (
    CuotaDay,
    CuotaItem,
    CuotaPlan,
    CuotasResponse,
    QuotaCapacity,
    QuotaImpact,
    QuotaScenario,
    QuotaSensitivity,
    QuotaStrategy,
)
from ml.policy import load_policy

NOTE = (
    "Probabilidad de que la cuota se pague con 7+ días de atraso o siga impaga. Etiquetas "
    "reconstruidas desde el Excel: validación provisional, no la evaluación oficial."
)


def _find(directory: Path | None) -> Path | None:
    if directory is None:
        return None
    for candidate in (
        directory / "cuotas_scoring.json",
        directory / "cuotas" / "cuotas_scoring.json",
    ):
        if candidate.is_file():
            return candidate
    return None


@lru_cache(maxsize=4)
def _read(path: Path, _stamp: int) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load(directory: Path | None) -> CuotasResponse:
    path = _find(directory)
    if path is None:
        return CuotasResponse(available=False)
    raw = _read(path, path.stat().st_mtime_ns)
    items = sorted((CuotaItem.model_validate(item) for item in raw["cuotas"]), key=lambda i: i.rank)
    return CuotasResponse(
        available=True,
        source=raw["fuente"],
        corte=raw["corte"],
        note=NOTE,
        gps_semana_nueva=raw.get("gps_semana_nueva", False),
        total=len(items),
        priority_count=sum(i.prioritized for i in items),
        expected_late=round(sum(i.probability for i in items), 1),
        items=items,
    )


def plan(directory: Path | None, capacity: int, daily: int | None = None) -> CuotaPlan:
    """Plan de contactos: `capacity` clientes (una gestión por cliente, aunque tenga 2 cuotas).

    Heurística transparente: se elige por riesgo esperado del cliente (suma de probabilidades de
    sus cuotas aún impagas); cada contacto se agenda `anticipacion_dias` antes del primer
    vencimiento, nunca antes del corte ni después del día previo al vencimiento y, si hay
    capacidad diaria, en el día libre más cercano. Las cuotas ya pagadas no entran.
    """
    data = load(directory)
    if not data.available:
        return CuotaPlan(available=False, capacity=capacity, note="No hay predicciones por cuota.")
    lead = timedelta(days=load_policy()["cuotas"]["anticipacion_dias"])
    groups: dict[str, list[CuotaItem]] = defaultdict(list)
    for item in data.items:
        if not item.pagada_antes:
            groups[item.id_contrato].append(item)
    ranked = sorted(
        groups.values(), key=lambda g: (-sum(i.probability for i in g), g[0].id_contrato)
    )[:capacity]
    first = {g[0].id_contrato: min(i.vencimiento for i in g) for g in ranked}
    start = data.corte
    used: dict = defaultdict(int)
    scheduled: dict[str, object] = {}
    unscheduled = 0
    for group in ranked:
        client = group[0].id_contrato
        # Nunca antes de que exista la información que sustenta el puntaje.
        ready = max([start, *(i.disponible_desde or start for i in group)])
        latest = max(first[client] - timedelta(days=1), ready)
        preferred = min(max(first[client] - lead, ready), latest)
        span = (latest - ready).days
        order = sorted(
            (ready + timedelta(days=k) for k in range(max(span, 0) + 1)),
            key=lambda d: (abs((d - preferred).days), d),
        )
        day = next((d for d in order if daily is None or used[d] < daily), None)
        if day is None:
            unscheduled += 1
            continue
        used[day] += 1
        scheduled[client] = day
    selected = [
        item.model_copy(update={"contactar_el": scheduled[item.id_contrato]})
        for group in ranked
        if group[0].id_contrato in scheduled
        for item in group
    ]
    selected.sort(key=lambda i: (i.contactar_el, -i.probability, i.id_contrato))
    days: dict = defaultdict(float)
    for item in selected:
        days[item.contactar_el] += item.probability
    covered = sum(i.probability for i in selected)
    return CuotaPlan(
        available=True,
        capacity=capacity,
        contacts=len(scheduled),
        daily_capacity=daily,
        unscheduled=unscheduled,
        selected=selected,
        by_day=[
            CuotaDay(date=d, count=used[d], expected_late=round(days[d], 2)) for d in sorted(used)
        ],
        expected_late_covered=round(covered, 1),
        share_of_expected=round(covered / data.expected_late, 3) if data.expected_late else None,
        note=NOTE + " Una gestión por cliente; toda gestión requiere revisión humana.",
    )


def plan_csv(selected: list[CuotaItem]) -> str:
    import csv
    from io import StringIO

    out = StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(
        [
            "id_contrato",
            "n_cuota",
            "vencimiento",
            "contactar_el",
            "probabilidad",
            "motivo",
            "accion",
            "canal",
            "revision_humana",
        ]
    )
    for item in selected:
        reason = " ".join(f.detail for f in item.factors if f.direction == "aumenta")
        writer.writerow(
            [
                item.id_contrato,
                item.cuota,
                item.vencimiento,
                item.contactar_el,
                f"{item.probability:.4f}",
                reason or "Sin factores que eleven el riesgo",
                item.action.titulo,
                item.action.canal,
                "requerida",
            ]
        )
    return out.getvalue()


CYCLES_PER_YEAR = 26  # ciclos de dos semanas
SCENARIOS = (("Conservador", 0.05), ("Moderado", 0.10), ("Optimista", 0.20))


def impact(
    directory: Path | None,
    capacity: int = 20,
    minutes_per_call: float = 6,
    amount_per_late: float = 150,
    implementation_cost: float = 3000,
    monthly_cost: float = 200,
) -> QuotaImpact:
    """Simulación: cobranza tradicional frente al plan por cliente con las MISMAS llamadas.

    La cobertura usa probabilidades del modelo (estimación, favorece al modelo) y el dinero usa
    supuestos editables. No mide atrasos evitados: eso requiere un piloto con grupo de control.
    """
    data = load(directory)
    if not data.available:
        return QuotaImpact(available=False)
    pending = [i for i in data.items if not i.pagada_antes]

    def strategy(name: str, chosen: list[CuotaItem], calls: int) -> QuotaStrategy:
        return QuotaStrategy(
            name=name,
            calls=calls,
            cuotas=len(chosen),
            clients=len({i.id_contrato for i in chosen}),
            expected_late_covered=round(sum(i.probability for i in chosen), 2),
            hours=round(calls * minutes_per_call / 60, 2),
        )

    # Tradicional: una llamada por cuota, primero lo ya atrasado y luego lo que vence antes.
    traditional = sorted(
        pending, key=lambda i: (-i.dias_atraso_actual, i.vencimiento, i.id_contrato, i.cuota)
    )[:capacity]
    by_risk = sorted(pending, key=lambda i: (-i.probability, i.rank))[:capacity]
    grouped = plan(directory, capacity)
    strategies = [
        strategy("Tradicional (atraso y vencimiento)", traditional, len(traditional)),
        strategy("Riesgo por cuota, sin agrupar", by_risk, len(by_risk)),
        strategy("Copilot: una gestión por cliente", grouped.selected, grouped.contacts),
    ]
    incremental = round(
        strategies[2].expected_late_covered - strategies[0].expected_late_covered, 2
    )
    saved = len(grouped.selected) - grouped.contacts
    first_year = implementation_cost + 12 * monthly_cost

    def annual_value(effect: float, amount: float) -> float:
        return max(incremental, 0) * effect * amount * CYCLES_PER_YEAR

    scenarios = []
    for name, effect in SCENARIOS:
        value = annual_value(effect, amount_per_late)
        scenarios.append(
            QuotaScenario(
                name=name,
                effectiveness=effect,
                avoided_per_cycle=round(max(incremental, 0) * effect, 2),
                value_per_year=round(value, 2),
                cost_first_year=round(first_year, 2),
                net_first_year=round(value - first_year, 2),
                roi=round((value - first_year) / first_year, 3) if first_year else None,
            )
        )
    unit = max(incremental, 0) * amount_per_late * CYCLES_PER_YEAR
    curve = []
    for size in sorted({capacity, capacity * 3, capacity * 6}):
        old = sorted(
            pending, key=lambda i: (-i.dias_atraso_actual, i.vencimiento, i.id_contrato, i.cuota)
        )[:size]
        base = sum(i.probability for i in old)
        new = sum(i.probability for i in plan(directory, size).selected)
        gain = max(new - base, 0) * SCENARIOS[1][1] * amount_per_late * CYCLES_PER_YEAR
        curve.append(
            QuotaCapacity(
                capacity=size,
                traditional=round(base, 2),
                grouped=round(new, 2),
                net_moderate=round(gain - first_year, 2),
            )
        )
    return QuotaImpact(
        available=True,
        source=data.source,
        capacity=capacity,
        strategies=strategies,
        calls_saved=saved,
        hours_saved_per_cycle=round(saved * minutes_per_call / 60, 2),
        incremental_covered=incremental,
        break_even_effectiveness=round(first_year / unit, 3) if unit else None,
        scenarios=scenarios,
        sensitivity=[
            QuotaSensitivity(
                amount=amount,
                effectiveness=effect,
                net_first_year=round(annual_value(effect, amount) - first_year, 2),
            )
            for amount in (amount_per_late / 2, amount_per_late, amount_per_late * 2)
            for _, effect in SCENARIOS
        ],
        by_capacity=curve,
        assumptions=[
            "Supone que una sola gestión sirve para las dos cuotas del cliente "
            "(vencen con una semana de diferencia): el piloto debe comprobarlo.",
            "Cobertura: suma de probabilidades del modelo (estimación; favorece al modelo).",
            f"Monto en riesgo por atraso S/ {amount_per_late:g}, {minutes_per_call:g} min por "
            f"llamada, implementación S/ {implementation_cost:g} y operación S/ {monthly_cost:g} "
            "al mes: supuestos editables, no son cifras de Millennium.",
            "Efectividad (atrasos evitados por cada atraso alcanzado): hipótesis sin medir.",
            f"{CYCLES_PER_YEAR} ciclos de dos semanas al año con la misma capacidad por ciclo.",
            "Horas ahorradas: llamadas que haría falta repetir para cubrir las mismas cuotas una "
            "por una; no se suman al dinero para no contar dos veces.",
        ],
    )
