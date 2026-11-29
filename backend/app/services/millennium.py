from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Protocol

from starlette.concurrency import run_in_threadpool

from app.config import ROOT, Settings
from app.schemas import PaymentObservation, SignalQuality, Source
from app.services.tracker import GPS_WINDOW_DAYS, TrackerClient, TrackerUnavailable
from app.services.workbook import PaymentHistory, WorkbookUnavailable, read_workbook

DEMO_CUTOFF = date(2026, 11, 23)
NOT_CONSULTED = SignalQuality(
    status="no consultada", observed_days=None, window_days=GPS_WINDOW_DAYS
)


class IntegrationUnavailable(Exception):
    pass


@dataclass(frozen=True)
class ContractSnapshot:
    id_contrato: str
    product: str | None
    fecha_corte: date
    due_date: date | None
    tracker_model: str | None
    payments: tuple[PaymentObservation, ...]
    gps: SignalQuality
    source: Source = "simulado"
    overdue_installments: int | None = None
    oldest_days_overdue: int | None = None


class MillenniumProvider(Protocol):
    async def snapshots(self) -> list[ContractSnapshot]: ...

    async def signal(self, contract_id: str) -> SignalQuality | None: ...


class MockMillennium:
    async def signal(self, contract_id: str) -> SignalQuality | None:
        return None

    async def snapshots(self) -> list[ContractSnapshot]:
        histories = [
            (1, 0, 2),
            (2, 5, 9),
            (0, 0, 0),
            (1, 2, 4),
            (0, 6, 4),
            (5, 4, 9),
            (0, 1, 0),
            (1, 4, 2),
            (2, 2, 1),
            (0, 2, 1),
            (0, 0, 3),
            (0, 1, 4),
            (0, 0, 1),
            (3, 6, 8),
            (3, 0, 0),
            (7, 6, 10),
            (2, 0, 2),
            (1, 3, 5),
            (1, 0, 1),
            (4, 7, 10),
        ]
        return [
            ContractSnapshot(
                id_contrato=f"MLN-{1041 + index}",
                product=("Vehicular", "Flota", "Motocicleta")[index % 3],
                fecha_corte=DEMO_CUTOFF,
                due_date=DEMO_CUTOFF + timedelta(days=2 + index % 6),
                tracker_model=("MC-A", "MC-B")[index % 2],
                gps=demo_signal((24, 20, 0, 12, 26, 6)[index % 6]),
                payments=tuple(
                    PaymentObservation(
                        due_date=DEMO_CUTOFF - timedelta(days=30 * (3 - month)),
                        days_late=delay,
                    )
                    for month, delay in enumerate(history)
                ),
            )
            for index, history in enumerate(histories)
        ]


def demo_signal(observed: int) -> SignalQuality:
    status = "suficiente" if observed >= 18 else "limitada" if observed else "sin señal"
    return SignalQuality(status=status, observed_days=observed, window_days=28)


@dataclass(frozen=True)
class HttpMillennium:
    tracker: TrackerClient
    workbook_path: str
    cutoff: date

    async def _histories(self) -> dict[str, PaymentHistory]:
        if not self.workbook_path:
            raise IntegrationUnavailable("Configura el archivo Excel de cuotas y pagos.")
        try:
            path = (ROOT / Path(self.workbook_path)).resolve()
            return await run_in_threadpool(read_workbook, path, self.cutoff)
        except WorkbookUnavailable as error:
            raise IntegrationUnavailable(str(error)) from None

    async def snapshots(self) -> list[ContractSnapshot]:
        histories = await self._histories()
        return [
            ContractSnapshot(
                id_contrato=contract_id,
                product=None,
                fecha_corte=self.cutoff,
                due_date=history.next_due_date,
                tracker_model=None,
                payments=history.payments,
                gps=NOT_CONSULTED,
                source="real",
                overdue_installments=history.overdue_installments,
                oldest_days_overdue=history.oldest_days_overdue,
            )
            for contract_id, history in histories.items()
        ]

    async def signal(self, contract_id: str) -> SignalQuality | None:
        history = (await self._histories()).get(contract_id)
        if history is None:
            return None
        try:
            coverage = await self.tracker.coverage(history.code, self.cutoff)
        except TrackerUnavailable as error:
            return SignalQuality(
                status="no disponible",
                observed_days=None,
                window_days=GPS_WINDOW_DAYS,
                note=str(error),
            )
        return SignalQuality(
            status="observada" if coverage.observed_days else "sin reportes",
            observed_days=coverage.observed_days,
            window_days=GPS_WINDOW_DAYS,
            note="La API devolvió una ventana parcial." if coverage.partial_window else None,
        )


def millennium_provider(settings: Settings) -> MillenniumProvider:
    if settings.millennium_api_mode == "http":
        return HttpMillennium(
            TrackerClient(settings.millennium_api_base_url, settings.millennium_api_key),
            settings.millennium_workbook_path,
            settings.millennium_cutoff_date,
        )
    return MockMillennium()
