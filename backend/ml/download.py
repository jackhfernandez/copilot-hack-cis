"""Descarga incremental de telemetría GPS con caché local, reintentos y límite compartido.

Privacidad: la caché no guarda coordenadas, direcciones ni códigos de unidad. Cada archivo
se identifica por contrato y contiene solo hora, velocidad, movimiento, odómetro y eventos.
"""

import asyncio
import gzip
import json
import os
import random
import re
import time as clock
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import httpx
from pydantic import SecretStr

LIMA = timezone(timedelta(hours=-5))
SHARED_LIMIT_PER_MINUTE = 240
MAX_RESPONSE_BYTES = 128 * 1024 * 1024
EVENT_LIMIT = 2000
MAX_EVENT_PAGES = 10
HARSH_MESSAGES = ("aceleracion brusca", "frenado brusco", "giro brusco")


class DownloadAborted(Exception):
    """Error que afecta a toda la descarga (credenciales, permisos o configuración)."""


class WindowFailed(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class RangeTooLarge(Exception):
    pass


class RateLimiter:
    """Ventana deslizante compartida por todos los trabajadores; respeta Retry-After."""

    def __init__(
        self,
        per_minute: int,
        now: Callable[[], float] = clock.monotonic,
        sleep: Callable = asyncio.sleep,
    ):
        if not 0 < per_minute <= SHARED_LIMIT_PER_MINUTE:
            raise ValueError(f"El límite debe estar entre 1 y {SHARED_LIMIT_PER_MINUTE}.")
        self.per_minute = per_minute
        self._now = now
        self._sleep = sleep
        self._sent: deque[float] = deque()
        self._blocked_until = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            while True:
                now = self._now()
                while self._sent and now - self._sent[0] >= 60:
                    self._sent.popleft()
                wait = self._blocked_until - now
                if len(self._sent) >= self.per_minute:
                    wait = max(wait, 60 - (now - self._sent[0]))
                if wait <= 0:
                    self._sent.append(now)
                    return
                await self._sleep(wait)

    def pause(self, seconds: float) -> None:
        self._blocked_until = max(self._blocked_until, self._now() + seconds)


def windows(start: date, end: date, days: int) -> list[tuple[date, date]]:
    """Ventanas [inicio, fin) ancladas en `start`; la última se recorta a `end`."""
    result = []
    current = start
    while current < end:
        upper = min(current + timedelta(days=days), end)
        result.append((current, upper))
        current = upper
    return result


def safe_name(contract: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", contract)


def cached_windows(directory: Path) -> list[tuple[date, date, Path]]:
    found = []
    for path in directory.glob("*.json.gz"):
        first, _, last = path.name.removesuffix(".json.gz").partition("_")
        try:
            found.append((date.fromisoformat(first), date.fromisoformat(last), path))
        except ValueError:
            continue
    return found


def pending_windows(directory: Path, start: date, end: date, days: int) -> list[tuple[date, date]]:
    """Solo lo que aún no cubre la caché (descarga incremental)."""
    covered = {
        first + timedelta(days=offset)
        for first, last, _ in cached_windows(directory)
        for offset in range((last - first).days)
    }
    missing = [
        start + timedelta(days=offset)
        for offset in range((end - start).days)
        if start + timedelta(days=offset) not in covered
    ]
    result = []
    while missing:
        first = missing[0]
        size = 1
        while size < min(days, len(missing)) and missing[size] == first + timedelta(days=size):
            size += 1
        result.append((first, first + timedelta(days=size)))
        missing = missing[size:]
    return result


def write_json_gz(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with gzip.open(temporary, "wt", encoding="utf-8") as file:
        json.dump(payload, file, separators=(",", ":"))
    os.replace(temporary, path)


def _number(value: object) -> float | None:
    match = re.search(r"-?\d+(?:[.,]\d+)?", str(value)) if value is not None else None
    return float(match.group().replace(",", ".")) if match else None


def odometer_km(value: object) -> float | None:
    """La API informa el odómetro con unidad ("628 km"); metros se convierten a km."""
    number = _number(value)
    if number is None:
        return None
    unit = re.sub(r"[^a-z]", "", str(value).lower())
    return number / 1000 if unit == "m" else number


def _flag(value: object) -> bool | None:
    text = str(value).strip().upper()
    return True if text == "ON" else False if text == "OFF" else None


def minimize_points(payload: dict) -> list[list]:
    """[hora_lima, km/h, movimiento, odómetro_km, maniobra_brusca]; descarta ubicación."""
    points = []
    for item in (payload.get("historial") or {}).get("items") or []:
        for position in item.get("positions") or []:
            sensors = position.get("sensores") or {}
            if not position.get("t"):
                continue
            harsh = any(
                name.lower().replace("ó", "o") in HARSH_MESSAGES
                and str(value).upper() not in ("", "0", "OFF", "FALSE", "NONE")
                for name, value in sensors.items()
            )
            valid = str(sensors.get("GNSS / GPS", "")).lower()
            speed = None if "sin ubic" in valid else _number(position.get("s"))
            points.append(
                [
                    position["t"],
                    speed,
                    _flag(sensors.get("Movimiento")),
                    odometer_km(sensors.get("Odómetro Total")),
                    int(harsh),
                ]
            )
    return points


def minimize_events(items: list[dict]) -> list[list]:
    """[id, tipo, mensaje_permitido, hora_utc, duración_s]; sin dirección ni coordenadas."""
    events = []
    for item in items:
        message = str(item.get("message") or "")
        keep = message if message.lower().replace("ó", "o").endswith(HARSH_MESSAGES) else ""
        events.append(
            [
                item.get("id"),
                str(item.get("type") or ""),
                keep,
                item.get("time"),
                item.get("duration_seconds"),
            ]
        )
    return events


@dataclass
class Summary:
    requested: int = 0
    downloaded: int = 0
    cached: int = 0
    failed: int = 0
    clipped: int = 0
    reasons: dict[str, int] = field(default_factory=dict)

    def fail(self, reason: str) -> None:
        self.failed += 1
        self.reasons[reason] = self.reasons.get(reason, 0) + 1


class Downloader:
    def __init__(
        self,
        base_url: str,
        api_key: SecretStr,
        cache: Path,
        limiter: RateLimiter,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        attempts: int = 5,
        workers: int = 4,
        sleep: Callable = asyncio.sleep,
    ):
        url = httpx.URL(base_url or "")
        if url.scheme != "https" or not url.host or url.userinfo or url.query:
            raise DownloadAborted("Configura MILLENNIUM_API_BASE_URL con una URL HTTPS válida.")
        if not api_key.get_secret_value():
            raise DownloadAborted("Falta MILLENNIUM_API_KEY en el archivo .env privado.")
        self.base_url = url
        self.api_key = api_key
        self.cache = cache
        self.limiter = limiter
        self.transport = transport
        self.attempts = attempts
        self.workers = workers
        self.sleep = sleep
        self.summary = Summary()

    async def _get(self, client: httpx.AsyncClient, code: str, params: dict) -> dict:
        reason = "error de conexión"
        for attempt in range(self.attempts):
            await self.limiter.acquire()
            self.summary.requested += 1
            try:
                # Nunca registrar la URL: contiene el código de unidad.
                response = await client.get(f"code/{code}", params=params)
            except httpx.HTTPError:
                await self.sleep(min(2**attempt, 30) + random.random())
                continue
            status = response.status_code
            if status == 200:
                if len(response.content) > MAX_RESPONSE_BYTES:
                    raise RangeTooLarge
                try:
                    payload = response.json()
                except ValueError:
                    raise WindowFailed("respuesta no válida") from None
                if not isinstance(payload, dict) or not payload.get("ok"):
                    raise WindowFailed("respuesta no confirmada")
                return payload
            if status in (401, 403):
                raise DownloadAborted(
                    f"La API rechazó la clave o el permiso (HTTP {status}). Revisa la clave."
                )
            if status == 429:
                retry = _number(response.headers.get("Retry-After")) or 15
                self.limiter.pause(retry + random.random())
                reason = "límite de peticiones"
                continue
            if status == 422 and "range_too_large" in response.text:
                raise RangeTooLarge
            if status >= 500:
                reason = f"HTTP {status}"
                await self.sleep(min(2**attempt, 30) + random.random())
                continue
            raise WindowFailed(f"HTTP {status}")
        raise WindowFailed(reason)

    async def _window(
        self, client: httpx.AsyncClient, contract: str, code: str, first: date, last: date
    ) -> None:
        start = datetime.combine(first, time.min, tzinfo=LIMA)
        end = datetime.combine(last, time.min, tzinfo=LIMA) - timedelta(seconds=1)
        params = {"from": start.isoformat(), "to": end.isoformat(), "limit": EVENT_LIMIT}
        try:
            payload = await self._get(client, code, params)
            events = payload.get("eventos") or {}
            items = list(events.get("items") or [])
            page = 1
            while events.get("hasMore") and page < MAX_EVENT_PAGES:
                page += 1
                events = (await self._get(client, code, {**params, "page": page})).get(
                    "eventos"
                ) or {}
                items.extend(events.get("items") or [])
        except RangeTooLarge:
            span = (last - first).days
            if span <= 1:
                self.summary.fail("rango demasiado grande")
                return
            middle = first + timedelta(days=span // 2)
            await self._window(client, contract, code, first, middle)
            await self._window(client, contract, code, middle, last)
            return
        except WindowFailed as error:
            self.summary.fail(error.reason)
            return
        served = [payload.get("desde"), payload.get("hasta")]
        if _empty(served):
            # No se guarda: con otra clave o permiso podrá volver a pedirse.
            self.summary.fail("intervalo no autorizado")
            return
        if _clipped(served, start, end):
            self.summary.clipped += 1
        write_json_gz(
            self.cache / safe_name(contract) / f"{first}_{last}.json.gz",
            {
                "desde": served[0],
                "hasta": served[1],
                "points": minimize_points(payload),
                "events": minimize_events(items),
            },
        )
        self.summary.downloaded += 1

    async def run(
        self,
        codes: dict[str, str],
        start: date,
        end: date,
        days: int = 7,
        progress: Callable[[int, int], None] | None = None,
    ) -> Summary:
        """Descarga [start, end). `end` es el corte: nunca se pide información posterior."""
        jobs: asyncio.Queue = asyncio.Queue()
        for contract, code in sorted(codes.items()):
            directory = self.cache / safe_name(contract)
            missing = pending_windows(directory, start, end, days)
            self.summary.cached += len(cached_windows(directory))
            for first, last in missing:
                jobs.put_nowait((contract, code, first, last))
        total = jobs.qsize()

        async with httpx.AsyncClient(
            base_url=self.base_url,
            headers={"Accept": "application/json", "X-API-Key": self.api_key.get_secret_value()},
            timeout=httpx.Timeout(90, connect=10),
            transport=self.transport,
        ) as client:

            async def worker() -> None:
                while not jobs.empty():
                    contract, code, first, last = jobs.get_nowait()
                    await self._window(client, contract, code, first, last)
                    if progress:
                        progress(total - jobs.qsize(), total)

            tasks = [asyncio.create_task(worker()) for _ in range(self.workers)]
            try:
                await asyncio.gather(*tasks)
            finally:
                for task in tasks:
                    task.cancel()
        return self.summary


def _empty(served: list) -> bool:
    try:
        first, last = (
            datetime.fromisoformat(str(value).replace("Z", "+00:00")) for value in served
        )
        return last <= first
    except (TypeError, ValueError):
        return True


def _clipped(served: list, start: datetime, end: datetime) -> bool:
    try:
        first, last = (
            datetime.fromisoformat(str(value).replace("Z", "+00:00")) for value in served
        )
        return first > start + timedelta(minutes=1) or last < end - timedelta(minutes=1)
    except (TypeError, ValueError):
        return True
