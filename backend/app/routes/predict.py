"""Predicción individual y masiva con el modelo entrenado."""

import binascii
from base64 import b64decode
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from starlette.concurrency import run_in_threadpool

from app.config import Settings, get_settings
from app.schemas import (
    BatchRequest,
    PredictionInfo,
    PredictionResult,
    SingleRequest,
    UploadedFile,
)
from app.services import batches, portfolio
from ml import inference

router = APIRouter(prefix="/api/predict")
Config = Annotated[Settings, Depends(get_settings)]


def _original(settings: Settings) -> portfolio.PortfolioData:
    try:
        data = portfolio.from_artifacts(settings.artifacts_dir())
    except portfolio.PortfolioUnavailable as error:
        raise HTTPException(409, str(error)) from error
    expected = "real" if settings.millennium_api_mode == "http" else "simulado"
    if data.source != expected:
        raise HTTPException(409, "Los resultados no corresponden al modo configurado.")
    return data


def _base_rate(data: portfolio.PortfolioData) -> float:
    return data.report.data.positives / max(data.report.data.labeled_rows, 1)


def _decode(file: UploadedFile) -> bytes:
    try:
        return b64decode(file.content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise inference.InputError([f"{file.name}: contenido no válido."]) from None


def _invalid(error: inference.InputError) -> HTTPException:
    return HTTPException(422, "\n".join(error.problems))


@router.get("/info")
def info(settings: Config) -> PredictionInfo:
    data = _original(settings)
    try:
        bundle = inference.load_bundle(data.directory)
    except inference.InputError as error:
        return PredictionInfo(ready=False, reason=error.problems[0], source=data.source)
    low, high = inference.cutoff_range(bundle)
    batch_id = batches.active_id(data.directory)
    return PredictionInfo(
        ready=True,
        source=data.source,
        model=bundle["name"],
        uses_gps=any(c in inference.GPS_FEATURES for c in bundle["columns"]),
        trained_cutoff=bundle["metadata"]["cutoff"],
        min_cutoff=low,
        max_cutoff=high,
        min_installments=inference.MIN_DUE,
        active_batch=batch_id,
        active_cutoff=batches.load(data.directory, batch_id)["cutoff"] if batch_id else None,
    )


def _example(kind: str) -> list[list]:
    """Filas ficticias para mostrar el formato (no corresponden a ningún cliente)."""
    start = date(2026, 9, 7)
    rows = []
    if kind == "cuotas":
        for contract, delays in (("EJEMPLO-001", [0, 1, 0, 0, 2, 0, 0, None]),
                                 ("EJEMPLO-002", [0, 3, 5, 4, 6, 9, None, None])):
            for number, delay in enumerate(delays, 1):
                due = start + timedelta(weeks=number - 1)
                paid = "" if delay is None else (due + timedelta(days=delay)).isoformat()
                if paid and paid >= "2026-11-01":
                    paid = ""
                rows.append([contract, number, due.isoformat(), paid, paid, "no"])
        return rows
    for contract, km in (("EJEMPLO-001", 120), ("EJEMPLO-002", 80)):
        for offset in range(28):
            day = date(2026, 10, 4) + timedelta(days=offset)
            if offset % 11 == 5:
                rows.append([contract, day.isoformat(), "sin señal", "", "", "", "", ""])
            else:
                value = km + (offset % 5) * 4
                rows.append([contract, day.isoformat(), "reportado", value, 9, 12, 0, 1])
    return rows


@router.get("/template/{kind}", response_class=Response)
def template(kind: str, ejemplo: bool = False) -> Response:
    if kind not in ("cuotas", "gps"):
        raise HTTPException(404, "Plantilla no encontrada.")
    columns = list(inference.PAYMENT_TEMPLATE) if kind == "cuotas" else inference.GPS_TEMPLATE
    rows = [columns, *(_example(kind) if ejemplo else [])]
    text = "".join(",".join(str(v) for v in row) + "\n" for row in rows)
    name = f"{'ejemplo' if ejemplo else 'plantilla'}_{kind}.csv"
    return Response(
        text.encode("utf-8-sig"),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


def _score(settings: Settings, request, installments, warnings, gps) -> tuple[dict, object]:
    data = _original(settings)
    bundle = inference.load_bundle(data.directory)
    result = inference.predict(bundle, installments, request.cutoff, gps)
    result["warnings"] = warnings + result["warnings"]
    return result, data


def _single(settings: Settings, request: SingleRequest) -> PredictionResult:
    import pandas as pd

    rows = [
        {
            "id_contrato": request.id_contrato,
            "numero_cuota": item.numero_cuota,
            "fecha_vencimiento": item.fecha_vencimiento,
            "fecha_primer_pago": item.fecha_primer_pago,
            "fecha_completada": item.fecha_completada,
            "refinanciada": "si" if item.refinanciada else "no",
        }
        for item in request.cuotas
    ]
    installments, warnings = inference.parse_installments(pd.DataFrame(rows))
    gps = None
    if request.gps_file is not None:
        file = request.gps_file
        activity, queried = inference.parse_gps(inference.read_table(file.name, _decode(file)))
        wanted = request.id_contrato.strip().upper()
        gps = (
            activity[activity.id_contrato == wanted],
            queried[queried.id_contrato == wanted],
        )
    result, data = _score(settings, request, installments, warnings, gps)
    return batches.to_result(result, data.source, _base_rate(data))


@router.post("/single")
async def single(request: SingleRequest, settings: Config) -> PredictionResult:
    try:
        return await run_in_threadpool(_single, settings, request)
    except inference.InputError as error:
        raise _invalid(error) from None


def _batch(settings: Settings, request: BatchRequest) -> PredictionResult:
    installments, warnings = inference.read_installment_file(
        request.cuotas.name, _decode(request.cuotas)
    )
    gps = None
    if request.gps is not None:
        gps = inference.parse_gps(inference.read_table(request.gps.name, _decode(request.gps)))
    result, data = _score(settings, request, installments, warnings, gps)
    batch_id = batches.save(data.directory, result)
    return batches.to_result(result, data.source, _base_rate(data), batch_id)


@router.post("/batch")
async def batch(request: BatchRequest, settings: Config) -> PredictionResult:
    try:
        return await run_in_threadpool(_batch, settings, request)
    except inference.InputError as error:
        raise _invalid(error) from None


def _stored(settings: Settings, batch_id: str) -> PredictionResult:
    data = _original(settings)
    try:
        result = batches.load(data.directory, batch_id)
    except batches.BatchNotFound:
        raise HTTPException(404, "Lote no encontrado.") from None
    return batches.to_result(result, data.source, _base_rate(data), batch_id)


@router.get("/batch/{batch_id}/export", response_class=Response)
def export(batch_id: str, settings: Config) -> Response:
    text = batches.export_csv(_stored(settings, batch_id))
    return Response(
        text.encode("utf-8-sig"),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="predicciones-lote-{batch_id}.csv"'},
    )


@router.post("/batch/{batch_id}/activate")
def activate(batch_id: str, settings: Config) -> PredictionInfo:
    data = _original(settings)
    try:
        batches.activate(data.directory, batch_id)
    except batches.BatchNotFound:
        raise HTTPException(404, "Lote no encontrado.") from None
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    return info(settings)


@router.post("/reset")
def reset(settings: Config) -> PredictionInfo:
    batches.reset(_original(settings).directory)
    return info(settings)
