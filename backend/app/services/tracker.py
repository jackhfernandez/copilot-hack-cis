"""Millennium Tracker's documented unit-history endpoint."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

import httpx
from pydantic import BaseModel, SecretStr, ValidationError

LIMA = timezone(timedelta(hours=-5))
GPS_WINDOW_DAYS = 1
MAX_RESPONSE_BYTES = 16 * 1024 * 1024


class TrackerUnavailable(Exception):
    pass


class Position(BaseModel):
    t: datetime


class HistoryItem(BaseModel):
    positions: list[Position] | None = None


class History(BaseModel):
    items: list[HistoryItem]


class TrackerHistory(BaseModel):
    ok: bool
    desde: datetime
    hasta: datetime
    historial: History


@dataclass(frozen=True)
class TrackerCoverage:
    observed_days: int
    partial_window: bool


@dataclass(frozen=True)
class TrackerClient:
    base_url: str
    api_key: SecretStr
    transport: httpx.AsyncBaseTransport | None = None

    async def coverage(self, code: str, cutoff: date) -> TrackerCoverage:
        end = datetime.combine(cutoff, time.min, tzinfo=LIMA)
        start = end - timedelta(days=GPS_WINDOW_DAYS)
        last_second = end - timedelta(seconds=1)
        response = await self._history(code, start, last_second)
        available_start = max(start, response.desde)
        available_end = min(last_second, response.hasta)
        if available_end < available_start:
            raise TrackerUnavailable("La ventana autorizada no cubre el período anterior al corte.")

        days = set()
        for item in response.historial.items:
            for position in item.positions or ():
                instant = _position_time(position.t)
                if available_start <= instant <= available_end:
                    days.add(instant.astimezone(LIMA).date())
        return TrackerCoverage(
            observed_days=len(days),
            partial_window=response.desde > start or response.hasta < last_second,
        )

    async def _history(self, code: str, start: datetime, last_second: datetime) -> TrackerHistory:
        try:
            base = httpx.URL(self.base_url)
        except httpx.InvalidURL as error:
            raise TrackerUnavailable("La URL de Millennium Tracker es inválida.") from error
        if (
            base.scheme != "https"
            or not base.host
            or base.userinfo
            or base.query
            or base.fragment
            or not self.api_key.get_secret_value()
        ):
            raise TrackerUnavailable("Configura la URL HTTPS y la clave de Millennium Tracker.")
        try:
            async with (
                httpx.AsyncClient(
                    base_url=base,
                    headers={
                        "Accept": "application/json",
                        "X-API-Key": self.api_key.get_secret_value(),
                    },
                    timeout=httpx.Timeout(35, connect=5),
                    transport=self.transport,
                ) as client,
                client.stream(
                    "GET",
                    f"code/{code}",
                    params={"from": start.isoformat(), "to": last_second.isoformat()},
                ) as response,
            ):
                if response.status_code == 429:
                    raise TrackerUnavailable("Millennium Tracker alcanzó su límite de solicitudes.")
                response.raise_for_status()
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(content) + len(chunk) > MAX_RESPONSE_BYTES:
                        raise TrackerUnavailable(
                            "La respuesta de Millennium Tracker es demasiado grande."
                        )
                    content.extend(chunk)
            result = TrackerHistory.model_validate_json(content)
        except httpx.HTTPStatusError as error:
            if error.response.status_code in {401, 403}:
                raise TrackerUnavailable(
                    "Millennium Tracker rechazó la clave o no autorizó el intervalo."
                ) from None
            raise TrackerUnavailable(
                "Millennium Tracker no devolvió el historial solicitado."
            ) from None
        except httpx.RequestError:
            raise TrackerUnavailable("No se pudo conectar con Millennium Tracker.") from None
        except ValidationError:
            raise TrackerUnavailable("La respuesta GPS no tiene el formato esperado.") from None
        if not result.ok or result.desde.utcoffset() is None or result.hasta.utcoffset() is None:
            raise TrackerUnavailable("Millennium Tracker no confirmó la ventana consultada.")
        return result


def _position_time(value: datetime) -> datetime:
    # Position timestamps without an offset are returned in local Lima time.
    return value.replace(tzinfo=LIMA) if value.utcoffset() is None else value
