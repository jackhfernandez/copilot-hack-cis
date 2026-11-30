"""Cartera servida por la API: artefactos del pipeline local o reglas sin modelo."""

import json
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from functools import lru_cache
from pathlib import Path

from app.schemas import (
    ContractDetail,
    ContractSummary,
    Count,
    Evidence,
    Impact,
    ImpactRequest,
    ImpactScenario,
    ModelReport,
    Portfolio,
    Review,
    ReviewRequest,
    SignalQuality,
)
from app.services.workbook import PaymentHistory
from ml.evaluate import priority_size
from ml.policy import business_rules, load_policy, recommend

_review_lock = threading.Lock()


class PortfolioUnavailable(Exception):
    pass


@dataclass
class PortfolioData:
    source: str
    cutoff: date
    contracts: list[ContractDetail]
    report: ModelReport | None = None
    directory: Path | None = None
    by_id: dict[str, ContractDetail] = field(default_factory=dict)
    # Lote confirmado que se está mostrando (None: cartera original).
    batch: str | None = None
    reviews_directory: Path | None = None

    def __post_init__(self) -> None:
        self.by_id = {item.id_contrato: item for item in self.contracts}

    @property
    def has_model(self) -> bool:
        return self.report is not None


def signal_evidence(signal: SignalQuality) -> Evidence:
    if signal.observed_days is None:
        detail = signal.note or "No hay telemetría consultada para este contrato."
    else:
        queried = signal.queried_days or signal.window_days
        detail = (
            f"Reportes GPS en {signal.observed_days} de {queried} días consultados. "
            "La ausencia de reportes no implica inactividad."
        )
        if signal.note:
            detail = f"{detail} {signal.note}"
    return Evidence(source="GPS", label="Cobertura de telemetría", detail=detail)


def payment_evidence(unpaid: int, oldest: int, payments: list) -> Evidence:
    late = sum(item["days_late"] > 0 for item in payments)
    detail = f"Cuotas vencidas sin completar antes del corte: {unpaid}"
    if unpaid:
        detail += f"; la más antigua tenía {oldest} días"
    detail += f". Pagadas con atraso: {late} de las últimas {len(payments)} completadas."
    return Evidence(source="Pagos", label="Cuotas y pagos", detail=detail)


def _reason(factors: list[dict], overdue: int, delay_days: int) -> str:
    if overdue >= delay_days:
        return f"Ya acumula {overdue} días de atraso"
    rising = [item["detail"] for item in factors if item["direction"] == "aumenta"]
    return " ".join(rising[:2]) or "Sin factores que eleven el riesgo"


def from_artifacts(directory: Path) -> PortfolioData:
    scoring_path, metrics_path = directory / "scoring.json", directory / "metrics.json"
    try:
        stamp = (scoring_path.stat().st_mtime_ns, metrics_path.stat().st_mtime_ns)
    except OSError:
        raise PortfolioUnavailable(
            "Aún no hay resultados del modelo. Ejecuta `python -m ml.cli demo` (demostración) "
            "o `python -m ml.cli entrenar` (datos reales)."
        ) from None
    try:
        return _load(directory, stamp)
    except (OSError, ValueError, KeyError) as error:
        raise PortfolioUnavailable(
            "Los resultados del modelo están dañados o son de otra versión; vuelve a generarlos."
        ) from error


@lru_cache(maxsize=2)
def _load(directory: Path, _stamp: tuple) -> PortfolioData:
    scoring = json.loads((directory / "scoring.json").read_text(encoding="utf-8"))
    report = ModelReport.model_validate_json(
        (directory / "metrics.json").read_text(encoding="utf-8")
    )
    contracts = contract_details(
        scoring["contracts"],
        cutoff=scoring["cutoff"],
        source=scoring["source"],
        delay_days=scoring["rules"]["delay_days"],
        base_rate=report.data.positives / max(report.data.labeled_rows, 1),
    )
    return PortfolioData(
        source=scoring["source"],
        cutoff=date.fromisoformat(scoring["cutoff"]),
        contracts=contracts,
        report=report,
        directory=directory,
    )


def contract_details(
    records: list[dict], *, cutoff: str, source: str, delay_days: int, base_rate: float
) -> list[ContractDetail]:
    """Convierte las fichas del pipeline o de un lote nuevo al contrato de la API."""
    contracts = []
    for rank, item in enumerate(records, 1):
        overdue = item["days_overdue"]
        level = (
            "en mora"
            if overdue >= delay_days
            else "alto"
            if item["prioritized"]
            else "medio"
            if item["probability"] >= base_rate
            else "bajo"
        )
        gps = SignalQuality(**item["gps"])
        unpaid = item["overdue_installments"]
        action = item["action"]
        contracts.append(
            ContractDetail(
                id_contrato=item["id_contrato"],
                fecha_corte=cutoff,
                rank=rank,
                probability=item["probability"],
                risk_level=level,
                prioritized=item["prioritized"],
                alert_reason=_reason(item["factors"], overdue, delay_days),
                recommended_action=action["titulo"],
                action_channel=action["canal"],
                action_deadline=action["plazo"],
                gps_status=gps.status,
                days_overdue=overdue,
                overdue_installments=unpaid,
                source=source,
                next_due_date=item["next_due_date"],
                factors=item["factors"],
                evidence=[
                    payment_evidence(unpaid, overdue, item["payments"]),
                    signal_evidence(gps),
                ],
                gps=gps,
                series=item["series"],
                payments=item["payments"],
                action=action,
                signals=item["features"],
                uncertainty=item.get("uncertainty"),
                data_quality=item.get("data_quality"),
            )
        )
    return contracts


def from_payments(
    histories: dict[str, PaymentHistory], cutoff: date, directory: Path
) -> PortfolioData:
    """Sin modelo entrenado: orden por antigüedad y cantidad de cuotas vencidas."""
    policy = load_policy()
    rules = business_rules(policy)
    ordered = sorted(
        histories.items(),
        key=lambda pair: (
            -pair[1].oldest_days_overdue,
            -pair[1].overdue_installments,
            pair[0],
        ),
    )
    capacity = priority_size(len(ordered), rules.priority_fraction)
    contracts = []
    for rank, (contract, history) in enumerate(ordered, 1):
        overdue = history.oldest_days_overdue
        unpaid = history.overdue_installments
        prioritized = rank <= capacity and unpaid > 0
        action = recommend(
            prioritized=prioritized,
            days_overdue=overdue,
            drivers=["pagos"] if unpaid else [],
            gps_state="no consultada",
            rules=rules,
            policy=policy,
        )
        payments = [
            {"due_date": item.due_date, "days_late": item.days_late}
            for item in history.payments[-20:]
        ]
        gps = SignalQuality(status="no consultada", observed_days=None, window_days=1)
        contracts.append(
            ContractDetail(
                id_contrato=contract,
                fecha_corte=cutoff,
                rank=rank,
                probability=None,
                risk_level="en mora"
                if overdue >= rules.delay_days
                else "alto"
                if prioritized
                else "medio"
                if unpaid
                else "bajo",
                prioritized=prioritized,
                alert_reason="Cuotas vencidas sin completar"
                if unpaid
                else "Sin cuotas vencidas abiertas al corte",
                recommended_action=action["titulo"],
                action_channel=action["canal"],
                action_deadline=action["plazo"],
                gps_status=gps.status,
                days_overdue=overdue,
                overdue_installments=unpaid,
                source="real",
                next_due_date=history.next_due_date,
                factors=[],
                evidence=[payment_evidence(unpaid, overdue, payments), signal_evidence(gps)],
                gps=gps,
                series=[],
                payments=payments,
                action=action,
                signals={},
            )
        )
    return PortfolioData(source="real", cutoff=cutoff, contracts=contracts, directory=directory)


def _reviews_path(data: PortfolioData) -> Path:
    return (data.reviews_directory or data.directory) / "revisiones.json"


def read_reviews(data: PortfolioData) -> dict[str, dict]:
    try:
        return json.loads(_reviews_path(data).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def with_review(contract: ContractDetail, reviews: dict) -> ContractDetail:
    stored = reviews.get(f"{contract.id_contrato}|{contract.fecha_corte}")
    return contract.model_copy(update={"review": Review(**stored) if stored else None})


def save_review(data: PortfolioData, contract: ContractDetail, request: ReviewRequest) -> Review:
    """Registra la decisión humana; no ejecuta ninguna gestión."""
    review = Review(
        **request.model_dump(),
        action_code=contract.action.code,
        reviewed_at=datetime.now(UTC),
    )
    with _review_lock:
        reviews = read_reviews(data)
        reviews[f"{contract.id_contrato}|{contract.fecha_corte}"] = review.model_dump(mode="json")
        path = _reviews_path(data)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(reviews, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
    return review


def summaries(data: PortfolioData) -> list[ContractSummary]:
    reviews = read_reviews(data)
    return [
        ContractSummary.model_validate(with_review(item, reviews), from_attributes=True)
        for item in data.contracts
    ]


def portfolio_summary(data: PortfolioData) -> Portfolio:
    rules = business_rules()
    items = data.contracts
    levels = Counter(item.risk_level for item in items)
    eligible = [item for item in items if item.days_overdue < rules.delay_days]
    expected = expected_priority = None
    histogram = []
    if data.has_model:
        expected = round(sum(item.probability for item in eligible), 1)
        expected_priority = round(sum(item.probability for item in eligible if item.prioritized), 1)
        edges = [0, 0.02, 0.05, 0.10, 0.20, 0.40, 1.01]
        labels = ["0–2%", "2–5%", "5–10%", "10–20%", "20–40%", "40–100%"]
        histogram = [
            Count(label=label, count=sum(low <= item.probability < high for item in eligible))
            for label, low, high in zip(labels, edges, edges[1:])
        ]
    drivers = Counter(
        next(factor.label for factor in item.factors if factor.direction == "aumenta")
        for item in items
        if item.prioritized and any(f.direction == "aumenta" for f in item.factors)
    )
    actions = Counter(
        item.recommended_action
        for item in items
        if item.prioritized or item.risk_level == "en mora"
    )
    reviews = read_reviews(data)
    return Portfolio(
        source=data.source,
        cutoff=data.cutoff,
        has_model=data.has_model,
        total=len(items),
        priority_count=sum(item.prioritized for item in items),
        in_default=levels["en mora"],
        early_overdue=sum(0 < item.days_overdue < rules.delay_days for item in items),
        expected_new_defaults=expected,
        expected_in_priority=expected_priority,
        without_signal=sum(item.gps_status == "sin reportes" for item in items),
        reviewed=sum(f"{item.id_contrato}|{item.fecha_corte}" in reviews for item in items),
        levels=[
            Count(label=name, count=levels[name]) for name in ("en mora", "alto", "medio", "bajo")
        ],
        histogram=histogram,
        drivers=[Count(label=label, count=count) for label, count in drivers.most_common(6)],
        actions=[Count(label=label, count=count) for label, count in actions.most_common()],
    )


def recall_for(report: ModelReport, strategy: str, fraction: float) -> float | None:
    """Recall medido en validación para una capacidad de atención (interpolación lineal)."""
    if not report.capacity:
        return None
    points = [(0.0, 0.0)] + [(p.fraction, getattr(p, strategy)) for p in report.capacity]
    points.append((1.0, 1.0))
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 <= fraction <= x1:
            return y0 + (y1 - y0) * (fraction - x0) / (x1 - x0) if x1 > x0 else y1
    return None


def impact(data: PortfolioData, request: ImpactRequest) -> Impact:
    """Escenario económico: combina estimaciones del modelo con supuestos del usuario."""
    if not data.has_model:
        raise PortfolioUnavailable("El análisis de impacto requiere un modelo validado.")
    summary = portfolio_summary(data)
    rules = business_rules()
    report = data.report
    eligible = sum(item.days_overdue < rules.delay_days for item in data.contracts)
    contacts = min(request.capacity or summary.priority_count, eligible)
    fraction = contacts / eligible if eligible else 0.0
    if request.capacity is None:
        fraction = rules.priority_fraction
    expected = summary.expected_new_defaults
    selected = getattr(report.gps_comparison, report.selected.feature_set)
    chosen = next(
        (
            row.test
            for row in report.table
            if row.model == report.selected.model and row.feature_set == report.selected.feature_set
        ),
        selected.test,
    )
    ours = recall_for(report, "model", fraction)
    rule = recall_for(report, "rule", fraction)
    scenarios = []
    for name, recall in (
        ("Selección al azar", fraction),
        ("Regla por atraso actual", report.heuristic.test.recall_at_20 if rule is None else rule),
        ("Millennium Copilot", chosen.recall_at_20 if ours is None else ours),
    ):
        if recall is None:
            continue
        reached = recall * expected
        avoided = reached * request.effectiveness
        protected = avoided * request.amount_per_case
        cost = contacts * request.cost_per_contact
        value = reached * request.amount_per_case
        scenarios.append(
            ImpactScenario(
                name=name,
                recall=recall,
                reached=round(reached, 2),
                avoided=round(avoided, 2),
                protected_amount=round(protected, 2),
                cost=round(cost, 2),
                net=round(protected - cost, 2),
                break_even_effectiveness=round(cost / value, 4) if value else None,
            )
        )
    return Impact(
        source=data.source,
        contacts=contacts,
        expected_new_defaults=expected,
        scenarios=scenarios,
        assumptions=[
            f"Estimación: nuevos atrasos en {rules.horizon_days} días = suma de probabilidades "
            "del modelo sobre contratos aún no morosos (depende de su calibración).",
            "Medido en validación histórica: alcance de cada estrategia según la capacidad "
            f"({fraction:.0%} de los contratos elegibles); al azar equivale a esa fracción.",
            "Supuestos editables, no medidos: monto en riesgo por caso, efectividad de la "
            "gestión y costo por contacto.",
            "Escenario por ciclo de dos semanas: no es un ahorro comprobado. La efectividad "
            "debe medirse con un piloto con grupo de control.",
        ],
    )
