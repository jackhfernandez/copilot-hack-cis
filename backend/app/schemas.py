from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

Probability = Annotated[float, Field(ge=0, le=1)]
Source = Literal["simulado", "real"]
Coverage = Literal[
    "suficiente",
    "limitada",
    "sin señal",
    "observada",
    "sin reportes",
    "no consultada",
    "no disponible",
]


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    millennium_mode: str
    ai_provider: str


class Evidence(BaseModel):
    source: Literal["Pagos", "GPS"]
    label: str
    detail: str


class Factor(BaseModel):
    label: str
    direction: Literal["aumenta", "reduce"]
    detail: str


class PaymentObservation(BaseModel):
    due_date: date
    days_late: int


class SignalQuality(BaseModel):
    status: Coverage
    observed_days: int | None
    window_days: int
    note: str | None = None


class ContractSummary(BaseModel):
    id_contrato: str
    product: str | None
    fecha_corte: date
    probability: Probability | None
    prioritized: bool
    alert_reason: str
    recommended_action: str
    gps_status: Coverage
    overdue_installments: int | None = None
    oldest_days_overdue: int | None = None
    source: Source = "simulado"


class ContractDetail(ContractSummary):
    next_due_date: date | None
    tracker_model: str | None
    factors: list[Factor]
    evidence: list[Evidence]
    gps: SignalQuality
    payments: list[PaymentObservation]


class ContractQueue(BaseModel):
    total: int
    priority_count: int
    priority_fraction: Probability
    items: list[ContractSummary]
    source: Source = "simulado"


class WeeklyMetric(BaseModel):
    cutoff: date
    baseline_recall: Probability
    advanced_recall: Probability


class ModelMetrics(BaseModel):
    status: Literal["demostracion", "pendiente"] = "demostracion"
    source: Source = "simulado"
    baseline_recall: Probability | None = None
    advanced_recall: Probability | None = None
    delta: float | None = None
    weekly: list[WeeklyMetric]
    example_signals: list[str]


class ChatRequest(BaseModel):
    id_contrato: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]


class ChatResponse(BaseModel):
    risk_summary: str
    alert_reason: str
    evidence: list[Evidence]
    recommended_action: str
    limitations: list[str]
    human_review_required: Literal[True] = True
    source: Source = "simulado"
