import pandas as pd

from app.schemas import ContractDetail, Evidence, Factor, ModelMetrics, SignalQuality, WeeklyMetric
from app.services.millennium import ContractSnapshot
from ml.evaluate import priority_size
from ml.predict import demo_probability, evaluation_csv
from ml.preprocessing import SNAPSHOT_KEY, BusinessRules

RULES = BusinessRules()


def contract_details(snapshots: list[ContractSnapshot]) -> list[ContractDetail]:
    ordered = sorted(
        (_detail(snapshot) for snapshot in snapshots),
        key=lambda item: (
            -(item.oldest_days_overdue or 0),
            -(item.overdue_installments or 0),
            -(item.probability or 0),
            item.id_contrato,
        ),
    )
    eligible = [item for item in ordered if item.source == "simulado" or item.overdue_installments]
    for contract in eligible[: priority_size(len(ordered), RULES.priority_fraction)]:
        contract.prioritized = True
    return ordered


def _detail(snapshot: ContractSnapshot) -> ContractDetail:
    if snapshot.source == "real":
        return _real_detail(snapshot)
    days_late = [payment.days_late for payment in snapshot.payments]
    late_count = sum(delay > 0 for delay in days_late)
    max_delay = max(days_late, default=0)
    payment_evidence = (
        f"{late_count} de {len(days_late)} pagos observados tuvieron atraso. "
        f"Mayor atraso registrado: {max_delay} días."
    )
    reason = (
        "Atrasos recurrentes en pagos"
        if late_count >= 2
        else "Atraso previo en pagos"
        if late_count
        else "Pagos observados al día"
    )
    action = (
        "Revisar el historial y valorar un recordatorio antes del vencimiento."
        if late_count
        else "Mantener seguimiento habitual y verificar el próximo vencimiento."
    )
    return ContractDetail(
        id_contrato=snapshot.id_contrato,
        product=snapshot.product,
        fecha_corte=snapshot.fecha_corte,
        next_due_date=snapshot.due_date,
        tracker_model=snapshot.tracker_model,
        probability=demo_probability(days_late),
        prioritized=False,
        alert_reason=reason,
        recommended_action=action,
        gps_status=snapshot.gps.status,
        gps=snapshot.gps,
        payments=list(snapshot.payments),
        factors=[
            Factor(
                label=reason,
                direction="aumenta" if late_count else "reduce",
                detail=payment_evidence,
            )
        ],
        evidence=[
            Evidence(source="Pagos", label="Historial reciente", detail=payment_evidence),
            Evidence(
                source="GPS",
                label="Cobertura de señal",
                detail=(
                    f"Señal en {snapshot.gps.observed_days} de {snapshot.gps.window_days} días. "
                    "La ausencia de señal no permite determinar actividad. "
                    "GPS no interviene en el puntaje simulado."
                ),
            ),
        ],
    )


def _real_detail(snapshot: ContractSnapshot) -> ContractDetail:
    unpaid = snapshot.overdue_installments or 0
    oldest = snapshot.oldest_days_overdue or 0
    late = sum(payment.days_late > 0 for payment in snapshot.payments)
    if unpaid:
        reason = "Cuotas vencidas sin completar"
        action = "Verificar el saldo actualizado y revisar si corresponde contactar al cliente."
    elif late:
        reason = "Atrasos observados en cuotas completadas"
        action = "Revisar el historial y valorar un recordatorio antes del próximo vencimiento."
    else:
        reason = "Sin atraso observado en las cuotas incluidas"
        action = "Verificar saldo y próximo vencimiento en el sistema de cobranzas."
    payment_evidence = (
        f"{unpaid} cuotas vencidas sin completar antes del corte"
        f"{f'; el mayor atraso era de {oldest} días' if unpaid else ''}. "
        f"{late} de {len(snapshot.payments)} cuotas completadas se pagaron con atraso."
    )
    return ContractDetail(
        id_contrato=snapshot.id_contrato,
        product=snapshot.product,
        fecha_corte=snapshot.fecha_corte,
        next_due_date=snapshot.due_date,
        tracker_model=snapshot.tracker_model,
        probability=None,
        prioritized=False,
        alert_reason=reason,
        recommended_action=action,
        gps_status=snapshot.gps.status,
        gps=snapshot.gps,
        payments=list(snapshot.payments),
        overdue_installments=unpaid,
        oldest_days_overdue=oldest,
        source="real",
        factors=[],
        evidence=[
            Evidence(source="Pagos", label="Cuotas y pagos del Excel", detail=payment_evidence),
            signal_evidence(snapshot.gps),
        ],
    )


def signal_evidence(signal: SignalQuality) -> Evidence:
    if signal.observed_days is None:
        detail = signal.note or "Consulta Millennium Tracker para verificar si hubo reportes."
    else:
        detail = (
            f"Reportes GPS en {signal.observed_days} de {signal.window_days} días consultados. "
            "La ausencia de reportes no implica inactividad."
        )
        if signal.note:
            detail = f"{detail} {signal.note}"
    return Evidence(source="GPS", label="Millennium Tracker", detail=detail)


def demo_metrics() -> ModelMetrics:
    weekly = [
        WeeklyMetric(cutoff=date, baseline_recall=baseline, advanced_recall=advanced)
        for date, baseline, advanced in [
            ("2026-08-03", 0.50, 0.60),
            ("2026-08-10", 0.60, 0.50),
            ("2026-08-17", 0.50, 0.50),
            ("2026-08-24", 0.60, 0.70),
        ]
    ]
    baseline = sum(row.baseline_recall for row in weekly) / len(weekly)
    advanced = sum(row.advanced_recall for row in weekly) / len(weekly)
    return ModelMetrics(
        baseline_recall=round(baseline, 4),
        advanced_recall=round(advanced, 4),
        delta=round(advanced - baseline, 4),
        weekly=weekly,
        example_signals=[
            "Frecuencia de pagos tardíos",
            "Atraso histórico promedio",
            "Cobertura de señal por modelo de rastreador (por validar)",
        ],
    )


def demo_export(contracts: list[ContractDetail]) -> str:
    # En la demo, evaluacion contiene un corte sintético por cada contrato.
    rows = pd.DataFrame(
        [(item.id_contrato, item.fecha_corte) for item in contracts], columns=SNAPSHOT_KEY
    ).sort_values("id_contrato")
    index = pd.MultiIndex.from_arrays(
        [
            [item.id_contrato for item in contracts],
            pd.to_datetime([item.fecha_corte for item in contracts], utc=True),
        ],
        names=SNAPSHOT_KEY,
    )
    predictions = pd.Series([item.probability for item in contracts], index=index, dtype=float)
    return evaluation_csv(rows, predictions)
