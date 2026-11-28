from dataclasses import dataclass
from datetime import date, timedelta
from typing import Protocol

import httpx
from pydantic import SecretStr

from app.config import Settings
from app.schemas import PaymentObservation

DEMO_CUTOFF = date(2026, 11, 23)


class IntegrationUnavailable(Exception):
    pass


@dataclass(frozen=True)
class ContractSnapshot:
    id_contrato: str
    product: str
    fecha_corte: date
    due_date: date
    tracker_model: str
    observed_days: int
    payments: tuple[PaymentObservation, ...]


class MillenniumProvider(Protocol):
    async def snapshots(self) -> list[ContractSnapshot]: ...


class MockMillennium:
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
                observed_days=(24, 20, 0, 12, 26, 6)[index % 6],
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


@dataclass(frozen=True)
class HttpMillennium:
    base_url: str
    api_key: SecretStr

    def client(self) -> httpx.AsyncClient:
        """Transporte para el futuro adaptador; la autenticación espera el contrato oficial."""
        return httpx.AsyncClient(base_url=self.base_url, timeout=10)

    async def snapshots(self) -> list[ContractSnapshot]:
        raise IntegrationUnavailable("El adaptador HTTP requiere la especificación de Millennium.")


def millennium_provider(settings: Settings) -> MillenniumProvider:
    if settings.millennium_api_mode == "http":
        return HttpMillennium(settings.millennium_api_base_url, settings.millennium_api_key)
    return MockMillennium()
