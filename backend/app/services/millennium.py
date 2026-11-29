"""Datos reales: cuotas del Excel y consulta puntual de cobertura en Millennium Tracker."""

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from starlette.concurrency import run_in_threadpool

from app.config import ROOT, Settings, private_dir
from app.schemas import SignalQuality
from app.services.tracker import GPS_WINDOW_DAYS, TrackerClient, TrackerUnavailable
from app.services.workbook import PaymentHistory, WorkbookUnavailable, read_workbook


class IntegrationUnavailable(Exception):
    pass


@dataclass(frozen=True)
class HttpMillennium:
    tracker: TrackerClient
    workbook_path: str
    cutoff: date

    async def histories(self) -> dict[str, PaymentHistory]:
        if not self.workbook_path:
            raise IntegrationUnavailable("Configura el archivo Excel de cuotas y pagos.")
        try:
            path = (ROOT / Path(self.workbook_path)).resolve()
            return await run_in_threadpool(read_workbook, path, self.cutoff)
        except WorkbookUnavailable as error:
            raise IntegrationUnavailable(str(error)) from None

    async def signal(self, contract_id: str) -> SignalQuality | None:
        history = (await self.histories()).get(contract_id)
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
            queried_days=GPS_WINDOW_DAYS,
            window_days=GPS_WINDOW_DAYS,
            note="La API devolvió una ventana parcial." if coverage.partial_window else None,
        )


def millennium_provider(settings: Settings) -> HttpMillennium | None:
    """Solo existe en modo real; la demostración nunca llama a servicios externos."""
    if settings.millennium_api_mode != "http":
        return None
    workbook = settings.millennium_workbook_path
    default = private_dir() / "millennium-cuotas-y-pagos-1nov.xlsx"
    if not workbook and default.is_file():
        workbook = str(default)
    return HttpMillennium(
        TrackerClient(settings.millennium_api_base_url, settings.millennium_api_key),
        workbook,
        settings.millennium_cutoff_date,
    )
