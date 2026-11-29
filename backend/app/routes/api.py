from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response

from app.config import Settings, get_settings
from app.schemas import (
    ChatRequest,
    ChatResponse,
    ContractDetail,
    ContractQueue,
    ContractSummary,
    Health,
    ModelMetrics,
)
from app.services.copilot import MockCopilot, asks_about_gps
from app.services.millennium import IntegrationUnavailable, MillenniumProvider, millennium_provider
from app.services.predictions import (
    RULES,
    contract_details,
    demo_export,
    demo_metrics,
    signal_evidence,
)

router = APIRouter(prefix="/api")
Config = Annotated[Settings, Depends(get_settings)]


def get_provider(settings: Config) -> MillenniumProvider:
    return millennium_provider(settings)


Provider = Annotated[MillenniumProvider, Depends(get_provider)]


async def get_contracts(provider: Provider) -> list[ContractDetail]:
    try:
        snapshots = await provider.snapshots()
    except IntegrationUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return contract_details(snapshots)


Contracts = Annotated[list[ContractDetail], Depends(get_contracts)]


def find_contract(contracts: list[ContractDetail], id_contrato: str) -> ContractDetail:
    for contract in contracts:
        if contract.id_contrato == id_contrato:
            return contract
    raise HTTPException(status_code=404, detail="Contrato no encontrado.")


async def with_signal(detail: ContractDetail, provider: MillenniumProvider) -> ContractDetail:
    try:
        gps = await provider.signal(detail.id_contrato)
    except IntegrationUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    if gps is None:
        return detail
    evidence = [item for item in detail.evidence if item.source != "GPS"]
    return detail.model_copy(
        update={
            "gps": gps,
            "gps_status": gps.status,
            "evidence": [*evidence, signal_evidence(gps)],
        }
    )


@router.get("/health")
def health(settings: Config) -> Health:
    return Health(millennium_mode=settings.millennium_api_mode, ai_provider=settings.ai_provider)


@router.get("/contracts")
def contracts(items: Contracts, settings: Config) -> ContractQueue:
    return ContractQueue(
        total=len(items),
        priority_count=sum(item.prioritized for item in items),
        priority_fraction=RULES.priority_fraction,
        items=[ContractSummary.model_validate(item, from_attributes=True) for item in items],
        source="real" if settings.millennium_api_mode == "http" else "simulado",
    )


@router.get("/contracts/{id}")
async def contract(
    id: str, items: Contracts, provider: Provider, gps: bool = False
) -> ContractDetail:
    detail = find_contract(items, id)
    return await with_signal(detail, provider) if gps else detail


@router.get("/alerts", response_model=list[ContractSummary])
def alerts(items: Contracts):
    return [item for item in items if item.prioritized]


@router.get("/models/metrics")
def metrics(settings: Config) -> ModelMetrics:
    if settings.millennium_api_mode == "http":
        return ModelMetrics(status="pendiente", source="real", weekly=[], example_signals=[])
    return demo_metrics()


@router.get(
    "/predictions/export",
    response_class=Response,
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
async def export(settings: Config, provider: Provider) -> Response:
    if settings.millennium_api_mode == "http":
        raise HTTPException(status_code=409, detail="No hay predicciones oficiales para exportar.")
    return Response(
        demo_export(await get_contracts(provider)),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="predicciones-simuladas.csv"',
            "X-Data-Source": "simulado",
        },
    )


@router.post("/copilot/chat")
async def chat(
    payload: ChatRequest, items: Contracts, settings: Config, provider: Provider
) -> ChatResponse:
    if settings.ai_provider != "mock":
        raise HTTPException(status_code=503, detail="Proveedor de IA aún no implementado.")
    detail = find_contract(items, payload.id_contrato)
    if asks_about_gps(payload.question):
        detail = await with_signal(detail, provider)
    return MockCopilot().answer(detail, payload.question, RULES)
