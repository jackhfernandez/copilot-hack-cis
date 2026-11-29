"""Descarga por lotes que conserva solo agregados diarios.

Cada lote se descarga a una carpeta temporal, se resume por vehículo y día y se borra antes de
pasar al siguiente. Los puntos individuales nunca se acumulan en disco ni en memoria.
"""

import json
import shutil
from collections.abc import Callable
from datetime import date
from pathlib import Path

import pandas as pd

from ml.download import Downloader, pending_windows, safe_name, write_json_gz
from ml.gps import COVERAGE_COLUMNS, DAILY_COLUMNS, load_cache


def _path(aggregates: Path, contract: str) -> Path:
    return aggregates / f"{safe_name(contract)}.json.gz"


def _read(path: Path) -> dict | None:
    import gzip

    try:
        with gzip.open(path, "rt", encoding="utf-8") as file:
            return json.load(file)
    except (OSError, ValueError):
        return None


def is_complete(aggregates: Path, contract: str, start: date, end: date) -> bool:
    stored = _read(_path(aggregates, contract))
    return bool(stored and stored["complete"] and stored["period"] == [str(start), str(end)])


async def download_aggregates(
    downloader: Downloader,
    codes: dict[str, str],
    start: date,
    end: date,
    aggregates: Path,
    gps_rules: dict,
    *,
    batch_size: int = 20,
    days: int = 7,
    progress: Callable[[int, int], None] | None = None,
) -> dict:
    """`downloader.cache` es la carpeta temporal. Reanudable: omite contratos completos."""
    pending = [c for c in sorted(codes) if not is_complete(aggregates, c, start, end)]
    skipped = len(codes) - len(pending)
    incomplete = 0
    for first in range(0, len(pending), batch_size):
        batch = pending[first : first + batch_size]
        try:
            await downloader.run({c: codes[c] for c in batch}, start, end, days=days)
            for contract in batch:
                raw = downloader.cache / safe_name(contract)
                complete = not pending_windows(raw, start, end, days)
                incomplete += not complete
                activity, coverage = load_cache(downloader.cache, [contract], gps_rules)
                write_json_gz(
                    _path(aggregates, contract),
                    {
                        "complete": complete,
                        "period": [str(start), str(end)],
                        "activity": json.loads(
                            activity[DAILY_COLUMNS[1:]].to_json(
                                orient="records", date_format="iso", double_precision=15
                            )
                        ),
                        "coverage": [str(day.date()) for day in coverage.fecha],
                    },
                )
        finally:
            # También ante errores: no quedan puntos en el disco.
            for contract in batch:
                shutil.rmtree(downloader.cache / safe_name(contract), ignore_errors=True)
        if progress:
            progress(min(first + batch_size, len(pending)), len(pending))
    summary = downloader.summary
    return {
        "contracts": len(codes),
        "already_complete": skipped,
        "incomplete": incomplete,
        "windows": summary.downloaded,
        "failed_windows": summary.failed,
        "failure_reasons": summary.reasons,
        "clipped_windows": summary.clipped,
        "requests": summary.requested,
    }


def load_aggregates(aggregates: Path, contracts: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Mismo formato que `ml.gps.load_cache`: (actividad diaria, días consultados)."""
    activity, coverage = [], []
    for contract in contracts:
        stored = _read(_path(aggregates, contract))
        if stored is None:
            continue
        activity.extend({"id_contrato": contract, **row} for row in stored["activity"])
        coverage.extend((contract, day) for day in stored["coverage"])
    daily = pd.DataFrame(activity, columns=DAILY_COLUMNS)
    queried = pd.DataFrame(coverage, columns=COVERAGE_COLUMNS)
    for frame in (daily, queried):
        frame["fecha"] = pd.to_datetime(frame.fecha, utc=True).dt.tz_localize(None)
    for column in DAILY_COLUMNS[2:-1]:
        daily[column] = pd.to_numeric(daily[column])
    daily["movimiento"] = daily.movimiento.astype(bool)
    return daily, queried
