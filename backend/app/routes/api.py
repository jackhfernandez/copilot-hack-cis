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
from app.services.copilot import MockCopilot
from app.services.millennium import IntegrationUnavailable, millennium_provider
from app.services.predictions import RULES, contract_details, demo_export, demo_metrics

router = APIRouter(prefix="/api")
Config = Annotated[Settings, Depends(get_settings)]


async def get_contracts(settings: Config) -> list[ContractDetail]:
    try:
        snapshots = await millennium_provider(settings).snapshots()
    except IntegrationUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return contract_details(snapshots)


Contracts = Annotated[list[ContractDetail], Depends(get_contracts)]


def find_contract(contracts: list[ContractDetail], id_contrato: str) -> ContractDetail:
    for contract in contracts:
        if contract.id_contrato == id_contrato:
            return contract
    raise HTTPException(status_code=404, detail="Contrato no encontrado.")


@router.get("/health")
def health(settings: Config) -> Health:
    return Health(millennium_mode=settings.millennium_api_mode, ai_provider=settings.ai_provider)


@router.get("/contracts")
def contracts(items: Contracts) -> ContractQueue:
    return ContractQueue(
        total=len(items),
        priority_count=sum(item.prioritized for item in items),
        priority_fraction=RULES.priority_fraction,
        items=[ContractSummary.model_validate(item, from_attributes=True) for item in items],
    )


@router.get("/contracts/{id}")
def contract(id: str, items: Contracts) -> ContractDetail:
    return find_contract(items, id)


@router.get("/alerts", response_model=list[ContractSummary])
def alerts(items: Contracts):
    return [item for item in items if item.prioritized]


@router.get("/models/metrics")
def metrics() -> ModelMetrics:
    return demo_metrics()


@router.get(
    "/predictions/export",
    response_class=Response,
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
def export(items: Contracts) -> Response:
    return Response(
        demo_export(items),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="predicciones-simuladas.csv"',
            "X-Data-Source": "simulado",
        },
    )


@router.post("/copilot/chat")
def chat(payload: ChatRequest, items: Contracts, settings: Config) -> ChatResponse:
    if settings.ai_provider != "mock":
        raise HTTPException(status_code=503, detail="Proveedor de IA aún no implementado.")
    return MockCopilot().answer(find_contract(items, payload.id_contrato), payload.question, RULES)
