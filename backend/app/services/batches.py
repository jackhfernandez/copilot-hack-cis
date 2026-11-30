"""Lotes de nuevas predicciones, aislados de los resultados originales de la competencia.

Cada lote vive en `<resultados>/lotes/<id>/`. Activarlo solo cambia lo que muestra la
aplicación; los archivos originales (CSV de entrega incluido) no se modifican.
"""

import csv
import json
import re
import secrets
from datetime import UTC, date, datetime
from io import StringIO
from pathlib import Path

from app.schemas import ContractDetail, PredictionResult
from app.services.portfolio import PortfolioData, contract_details

BATCH_ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{6}")


class BatchNotFound(Exception):
    pass


def _root(directory: Path) -> Path:
    return directory / "lotes"


def to_result(result: dict, source: str, base_rate: float, batch_id: str | None = None):
    items = contract_details(
        result["records"],
        cutoff=result["cutoff"],
        source=source,
        delay_days=7,
        base_rate=base_rate,
    )
    return PredictionResult(
        id=batch_id,
        cutoff=date.fromisoformat(result["cutoff"]),
        model=result["model"],
        trained_cutoff=date.fromisoformat(result["trained_cutoff"]),
        uses_gps=result["uses_gps"],
        contracts=result["contracts"],
        scored=sum(item.risk_level != "en mora" for item in items),
        in_default=sum(item.risk_level == "en mora" for item in items),
        priority_count=sum(item.prioritized for item in items),
        insufficient=result["insufficient"],
        warnings=result["warnings"],
        items=items,
    )


def save(directory: Path, result: dict) -> str:
    batch_id = f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
    folder = _root(directory) / batch_id
    folder.mkdir(parents=True)
    (folder / "lote.json").write_text(
        json.dumps(result, ensure_ascii=False, allow_nan=False, default=str), encoding="utf-8"
    )
    return batch_id


def load(directory: Path, batch_id: str) -> dict:
    # El identificador se valida antes de usarlo como ruta.
    if not BATCH_ID.fullmatch(batch_id):
        raise BatchNotFound
    try:
        return json.loads((_root(directory) / batch_id / "lote.json").read_text("utf-8"))
    except (OSError, ValueError):
        raise BatchNotFound from None


def active_id(directory: Path) -> str | None:
    try:
        batch_id = json.loads((_root(directory) / "activo.json").read_text("utf-8"))["id"]
        load(directory, batch_id)
    except (OSError, ValueError, KeyError, TypeError, BatchNotFound):
        return None
    return batch_id


def activate(directory: Path, batch_id: str) -> None:
    if not load(directory, batch_id)["records"]:
        raise ValueError("El lote no tiene contratos puntuados.")
    path = _root(directory) / "activo.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"id": batch_id}), encoding="utf-8")
    temporary.replace(path)


def reset(directory: Path) -> None:
    (_root(directory) / "activo.json").unlink(missing_ok=True)


def active_portfolio(original: PortfolioData) -> PortfolioData:
    """La cartera original o, si hay un lote confirmado, la cartera cargada."""
    batch_id = active_id(original.directory)
    if batch_id is None:
        return original
    result = load(original.directory, batch_id)
    report = original.report
    base_rate = report.data.positives / max(report.data.labeled_rows, 1)
    items = to_result(result, original.source, base_rate).items
    return PortfolioData(
        source=original.source,
        cutoff=date.fromisoformat(result["cutoff"]),
        contracts=items,
        report=report,
        directory=original.directory,
        batch=batch_id,
        reviews_directory=_root(original.directory) / batch_id,
    )


def _safe(value) -> str:
    text = "" if value is None else str(value)
    # Evita que una hoja de cálculo interprete el texto como fórmula.
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t") else text


def export_csv(result: PredictionResult) -> str:
    output = StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(
        ["id_contrato", "fecha_corte", "estado", "probabilidad", "en_alerta", "dias_atraso",
         "calidad_datos", "motivo", "accion", "plazo", "requiere_revision_humana"]
    )
    for item in result.items:
        late = item.risk_level == "en mora"
        quality = item.data_quality.level if item.data_quality else ""
        writer.writerow(
            [
                _safe(v)
                for v in (
                    item.id_contrato, result.cutoff, "en mora" if late else "puntuado",
                    "" if late else f"{item.probability:.6f}",
                    "si" if item.prioritized else "no", item.days_overdue, quality,
                    item.alert_reason, item.recommended_action, item.action_deadline, "si",
                )
            ]
        )
    for entry in result.insufficient:
        writer.writerow(
            [_safe(entry.id_contrato), result.cutoff, "información insuficiente", "", "", "", "",
             _safe(" ".join(entry.reasons)), "Completar los datos", "", "si"]
        )
    return output.getvalue()


__all__ = ["ContractDetail", "activate", "active_id", "active_portfolio", "export_csv", "load"]
