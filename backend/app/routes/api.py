from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from starlette.concurrency import run_in_threadpool

from app.agent import service
from app.agent.operations import build_plan, report_markdown
from app.config import Settings, get_settings
from app.schemas import (
    ChatRequest,
    ChatResponse,
    ContractDetail,
    ContractQueue,
    ContractSummary,
    CuotaPlan,
    CuotasResponse,
    Health,
    Impact,
    ImpactRequest,
    ModelMetrics,
    Plan,
    Portfolio,
    QuotaImpact,
    Review,
    ReviewRequest,
)
from app.services import batches, cuotas, portfolio
from app.services.millennium import HttpMillennium, IntegrationUnavailable, millennium_provider
from ml.policy import business_rules

router = APIRouter(prefix="/api")
Config = Annotated[Settings, Depends(get_settings)]


def get_provider(settings: Config) -> HttpMillennium | None:
    return millennium_provider(settings)


Provider = Annotated[HttpMillennium | None, Depends(get_provider)]


def _has_artifacts(settings: Settings) -> bool:
    return (settings.artifacts_dir() / "scoring.json").is_file()


async def get_data(settings: Config, provider: Provider) -> portfolio.PortfolioData:
    directory = settings.artifacts_dir()
    try:
        if _has_artifacts(settings) or provider is None:
            data = await run_in_threadpool(portfolio.from_artifacts, directory)
            expected = "real" if provider is not None else "simulado"
            # Nunca presentar la demostración como real ni al revés.
            if data.source != expected:
                raise portfolio.PortfolioUnavailable(
                    f"La carpeta de resultados contiene datos '{data.source}' y el modo "
                    f"configurado es '{expected}'."
                )
            return await run_in_threadpool(batches.active_portfolio, data)
        histories = await provider.histories()
        return portfolio.from_payments(histories, provider.cutoff, directory)
    except (portfolio.PortfolioUnavailable, IntegrationUnavailable) as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


Data = Annotated[portfolio.PortfolioData, Depends(get_data)]


def find_contract(data: portfolio.PortfolioData, id_contrato: str) -> ContractDetail:
    contract = data.by_id.get(id_contrato)
    if contract is None:
        raise HTTPException(status_code=404, detail="Contrato no encontrado.")
    return portfolio.with_review(contract, portfolio.read_reviews(data))


@router.get("/health")
def health(settings: Config) -> Health:
    return Health(
        millennium_mode=settings.millennium_api_mode,
        ai_provider=settings.ai_provider,
        model_ready=_has_artifacts(settings),
        live_gps=settings.millennium_api_mode == "http"
        and bool(settings.millennium_api_key.get_secret_value()),
    )


@router.get("/contracts")
def contracts(data: Data) -> ContractQueue:
    items = portfolio.summaries(data)
    return ContractQueue(
        total=len(items),
        priority_count=sum(item.prioritized for item in items),
        priority_fraction=business_rules().priority_fraction,
        cutoff=data.cutoff,
        items=items,
        source=data.source,
        has_model=data.has_model,
        label_source=data.report.label_source if data.report else None,
        evaluation_source=data.report.evaluation_source if data.report else None,
    )


@router.get("/contracts/{id}")
async def contract(id: str, data: Data, provider: Provider, gps: bool = False) -> ContractDetail:
    detail = find_contract(data, id)
    if not gps or provider is None:
        return detail
    try:
        signal = await provider.signal(id)
    except IntegrationUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    if signal is None:
        return detail
    # La consulta en vivo se añade como evidencia; no cambia el puntaje del corte.
    live = portfolio.signal_evidence(signal).model_copy(
        update={"label": "Consulta en vivo (24 h previas al corte)"}
    )
    update = {"evidence": [*detail.evidence, live]}
    if not data.has_model:
        update = {
            "gps": signal,
            "gps_status": signal.status,
            "evidence": [item for item in detail.evidence if item.source != "GPS"] + [live],
        }
    return detail.model_copy(update=update)


@router.post("/contracts/{id}/review")
def review(id: str, payload: ReviewRequest, data: Data) -> Review:
    return portfolio.save_review(data, find_contract(data, id), payload)


@router.get("/alerts")
def alerts(data: Data) -> list[ContractSummary]:
    return [item for item in portfolio.summaries(data) if item.prioritized]


@router.get("/portfolio")
def summary(data: Data) -> Portfolio:
    return portfolio.portfolio_summary(data)


@router.get("/models/metrics")
def metrics(data: Data) -> ModelMetrics:
    return ModelMetrics(
        status="disponible" if data.report else "pendiente",
        source=data.source,
        report=data.report,
    )


@router.post("/impact")
def impact(payload: ImpactRequest, data: Data) -> Impact:
    try:
        return portfolio.impact(data, payload)
    except portfolio.PortfolioUnavailable as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


def _download(data: portfolio.PortfolioData, filename: str, name: str) -> Response:
    path = data.directory / filename
    if not data.has_model or not path.is_file():
        raise HTTPException(status_code=409, detail="No hay predicciones del modelo para exportar.")
    suffix = "-simuladas" if data.source == "simulado" else ""
    if data.source == "real" and (
        data.report.label_source != "oficial"
        or data.report.evaluation_source not in ("oficial", "plantilla")
    ):
        suffix = "-provisionales"
    return Response(
        path.read_bytes(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{name}{suffix}.csv"',
            "X-Data-Source": data.source,
        },
    )


CSV_RESPONSE = {200: {"content": {"text/csv": {"schema": {"type": "string"}}}}}


@router.get("/predictions/export", response_class=Response, responses=CSV_RESPONSE)
def export_predictions(data: Data) -> Response:
    return _download(data, "predicciones.csv", "predicciones")


@router.get("/alerts/export", response_class=Response, responses=CSV_RESPONSE)
def export_alerts(data: Data) -> Response:
    return _download(data, "alertas.csv", "alertas")


@router.get("/ranking/export", response_class=Response, responses=CSV_RESPONSE)
def export_ranking(data: Data) -> Response:
    return _download(data, "reportes/ranking_top20.csv", "ranking-top20")


@router.get("/plan")
def plan(data: Data, capacity: Annotated[int | None, Query(ge=1, le=100_000)] = None) -> Plan:
    if not data.has_model:
        raise HTTPException(status_code=409, detail="El plan requiere un modelo validado.")
    return Plan(**build_plan(data, capacity))


@router.get("/report/export", response_class=Response)
def export_report(data: Data) -> Response:
    suffix = "-simulado" if data.source == "simulado" else ""
    return Response(
        report_markdown(data).encode("utf-8-sig"),
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="informe-{data.cutoff}{suffix}.md"'},
    )


@router.get("/cuotas")
def cuotas_list(data: Data) -> CuotasResponse:
    return cuotas.load(data.directory)


@router.get("/cuotas/plan")
def cuotas_plan(
    data: Data,
    capacity: Annotated[int, Query(ge=1, le=100_000)] = 20,
    daily: Annotated[int | None, Query(ge=1, le=10_000)] = None,
) -> CuotaPlan:
    return cuotas.plan(data.directory, capacity, daily)


@router.get("/cuotas/impacto")
def cuotas_impact(
    data: Data,
    capacity: Annotated[int, Query(ge=1, le=100_000)] = 20,
    minutes: Annotated[float, Query(gt=0, le=120)] = 6,
    amount: Annotated[float, Query(gt=0, le=1_000_000)] = 150,
    implementation: Annotated[float, Query(ge=0, le=10_000_000)] = 3000,
    monthly: Annotated[float, Query(ge=0, le=1_000_000)] = 200,
) -> QuotaImpact:
    return cuotas.impact(data.directory, capacity, minutes, amount, implementation, monthly)


@router.get("/cuotas/export", response_class=Response, responses=CSV_RESPONSE)
def cuotas_export(
    data: Data,
    capacity: Annotated[int, Query(ge=1, le=100_000)] = 20,
    daily: Annotated[int | None, Query(ge=1, le=10_000)] = None,
) -> Response:
    result = cuotas.plan(data.directory, capacity, daily)
    if not result.available:
        raise HTTPException(status_code=409, detail="No hay predicciones por cuota.")
    name = "plan-cuotas-simulado" if data.source == "simulado" else "plan-cuotas-provisional"
    return Response(
        cuotas.plan_csv(result.selected),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{name}.csv"',
            "X-Data-Source": data.source,
        },
    )


@router.post("/agent/chat")
def chat(payload: ChatRequest, data: Data, settings: Config) -> ChatResponse:
    if payload.id_contrato:
        find_contract(data, payload.id_contrato)
    return service.respond(data, payload, settings)
