"""Riesgo por cuota: lectura del resultado del pipeline y plan de cobranza por capacidad."""

import json
from collections import defaultdict
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from app.schemas import CuotaDay, CuotaItem, CuotaPlan, CuotasResponse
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
        latest = first[client] - timedelta(days=1)
        preferred = min(max(first[client] - lead, start), latest)
        span = (latest - start).days
        order = sorted(
            (start + timedelta(days=k) for k in range(max(span, 0) + 1)),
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
