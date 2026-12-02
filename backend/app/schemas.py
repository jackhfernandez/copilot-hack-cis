from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

Probability = Annotated[float, Field(ge=0, le=1)]
Source = Literal["simulado", "real"]
Coverage = Literal["observada", "sin reportes", "no consultada", "no disponible"]
RiskLevel = Literal["en mora", "alto", "medio", "bajo"]
Decision = Literal["aprobada", "ajustada", "descartada"]
Engine = Literal["auto", "local", "ollama"]


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    millennium_mode: str
    ai_provider: str
    model_ready: bool
    live_gps: bool = False


class Evidence(BaseModel):
    source: Literal["Pagos", "GPS", "Modelo", "Política", "Cartera"]
    label: str
    detail: str


class Factor(BaseModel):
    feature: str
    group: Literal["pagos", "actividad", "senal"]
    label: str
    direction: Literal["aumenta", "reduce"]
    detail: str
    weight: float


class PaymentObservation(BaseModel):
    due_date: date
    days_late: int


class SignalQuality(BaseModel):
    status: Coverage
    observed_days: int | None
    queried_days: int | None = None
    window_days: int
    note: str | None = None


class ActivityDay(BaseModel):
    date: date
    state: Literal["reportado", "sin señal", "no consultado"]
    km: float | None
    active_hours: int | None


class Action(BaseModel):
    code: str
    titulo: str
    canal: str
    plazo: str
    guion: str
    requires_human_review: Literal[True] = True


class ReviewRequest(BaseModel):
    decision: Decision
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


class Review(ReviewRequest):
    action_code: str
    reviewed_at: datetime


class ContractSummary(BaseModel):
    id_contrato: str
    fecha_corte: date
    rank: int
    probability: Probability | None
    risk_level: RiskLevel
    prioritized: bool
    alert_reason: str
    recommended_action: str
    action_channel: str
    action_deadline: str
    gps_status: Coverage
    days_overdue: int
    overdue_installments: int
    review: Review | None = None
    source: Source


class Uncertainty(BaseModel):
    low: Probability
    high: Probability
    models: int


class DataQuality(BaseModel):
    level: Literal["suficiente", "limitada"]
    notes: list[str]


class ContractDetail(ContractSummary):
    next_due_date: date | None
    factors: list[Factor]
    evidence: list[Evidence]
    gps: SignalQuality
    series: list[ActivityDay]
    payments: list[PaymentObservation]
    action: Action
    signals: dict[str, float | None]
    uncertainty: Uncertainty | None = None
    data_quality: DataQuality | None = None


class ContractQueue(BaseModel):
    total: int
    priority_count: int
    priority_fraction: Probability
    cutoff: date
    items: list[ContractSummary]
    source: Source
    has_model: bool
    label_source: str | None
    evaluation_source: str | None


class Count(BaseModel):
    label: str
    count: int


class Portfolio(BaseModel):
    source: Source
    cutoff: date
    has_model: bool
    total: int
    priority_count: int
    in_default: int
    early_overdue: int
    expected_new_defaults: float | None
    expected_in_priority: float | None
    without_signal: int
    reviewed: int
    levels: list[Count]
    histogram: list[Count]
    drivers: list[Count]
    actions: list[Count]


class Scores(BaseModel):
    recall_at_20: float | None
    precision_at_20: float | None
    average_precision: float | None
    roc_auc: float | None
    brier: float
    rows: int
    positives: int


class ModelRow(BaseModel):
    model: str
    family: str
    feature_set: Literal["pagos", "pagos_gps"]
    development: Scores
    test: Scores


class ReferenceScores(BaseModel):
    development: Scores
    test: Scores


class SetScores(ReferenceScores):
    all: Scores


class HeuristicScores(ReferenceScores):
    all: Scores | None = None


class Interval(BaseModel):
    low: float
    high: float
    rounds: int
    share_positive: float | None = None


class ModelDelta(BaseModel):
    model: str
    delta: float


class GpsComparison(BaseModel):
    model: str
    family: str
    pagos: SetScores
    pagos_gps: SetScores
    interval: Interval | None
    by_model: list[ModelDelta]


class WeeklyMetric(BaseModel):
    cutoff: date
    period: Literal["desarrollo", "prueba"]
    positives: int
    baseline_recall: Probability
    advanced_recall: Probability
    rule_recall: Probability | None = None
    operative_recall: Probability | None = None


class SelectedModel(BaseModel):
    model: str
    feature_set: Literal["pagos", "pagos_gps"]


class DataSummary(BaseModel):
    contracts: int
    installments: int
    labeled_rows: int
    positives: int
    contracts_with_gps: int
    gps_vehicle_days: int
    gps_queried_days: int
    training_rows: int | None = None


class FeatureQuality(BaseModel):
    feature: str
    group: Literal["pagos", "gps"]
    missing: float
    unique: int
    issues: list[str]
    mean_positive: float | None = None
    mean_negative: float | None = None
    standardized_difference: float | None = None


class Finding(BaseModel):
    title: str
    detail: str


class Diagnostics(BaseModel):
    gps_only: ReferenceScores


class Nested(BaseModel):
    model: Scores
    rule: Scores
    cutoffs: int


class Calibration(BaseModel):
    applied: bool
    brier_before: float | None
    brier_after: float | None


class CapacityPoint(BaseModel):
    fraction: Probability
    model: Probability
    rule: Probability
    payments: Probability


class AblationRow(BaseModel):
    group: str
    features: int
    development: Scores
    test: Scores


class Importance(BaseModel):
    feature: str
    label: str
    group: Literal["pagos", "actividad", "senal"]
    weight: float


class TrendPoint(BaseModel):
    cutoff: date
    contracts: int
    current: int
    early_overdue: int
    in_default: int
    new_default_rate: float | None
    expected_new_defaults: float | None
    observed_new_defaults: int | None


class RiskInterval(BaseModel):
    low: float
    high: float


class WeeklyRates(BaseModel):
    cutoff: date
    rate_late: float | None
    rate_current: float | None


class EarlyDelay(BaseModel):
    rate_late: float
    rate_current: float
    relative_risk: float | None
    interval: RiskInterval | None
    rows_late: int
    rows_current: int
    share_of_rows: float
    share_of_new_defaults: float
    weekly: list[WeeklyRates]


class Submission(BaseModel):
    rows: int
    rows_in_default: int
    default_mode: str
    historical_persistence: float | None


class Denominator(BaseModel):
    strategy: str
    eligible_only: float
    all_contracts: float
    eligible_share_marked: float


class ModelReport(BaseModel):
    source: Source
    cutoff: date
    generated_at: datetime
    label_source: str
    evaluation_source: str
    selected: SelectedModel
    table: list[ModelRow]
    heuristic: HeuristicScores
    operative: SetScores | None = None
    best_payments: str | None = None
    diagnostics: Diagnostics | None = None
    nested: Nested | None = None
    uncertainty: dict[str, Interval | None] = {}
    calibration: Calibration | None = None
    capacity: list[CapacityPoint] = []
    ablation: list[AblationRow] = []
    importance: list[Importance] = []
    trend: list[TrendPoint] = []
    early_delay: EarlyDelay | None = None
    submission: Submission | None = None
    denominators: list[Denominator] = []
    weekly: list[WeeklyMetric]
    gps_comparison: GpsComparison
    development_cutoffs: list[date]
    test_cutoffs: list[date]
    data: DataSummary
    quality: list[FeatureQuality]
    findings: list[Finding]


class ModelMetrics(BaseModel):
    status: Literal["disponible", "pendiente"]
    source: Source
    report: ModelReport | None = None


class ImpactRequest(BaseModel):
    amount_per_case: Annotated[float, Field(gt=0, le=1_000_000)]
    effectiveness: Probability
    cost_per_contact: Annotated[float, Field(ge=0, le=100_000)]
    capacity: Annotated[int, Field(ge=1, le=100_000)] | None = None


class ImpactScenario(BaseModel):
    name: str
    recall: Probability
    reached: float
    avoided: float
    protected_amount: float
    cost: float
    net: float
    break_even_effectiveness: float | None = None


class Impact(BaseModel):
    source: Source
    contacts: int
    expected_new_defaults: float
    scenarios: list[ImpactScenario]
    assumptions: list[str]


ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


ContractId = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")
]
DateText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)]


class UploadedFile(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    content_base64: Annotated[str, StringConstraints(min_length=1, max_length=11_000_000)]


class InstallmentInput(BaseModel):
    numero_cuota: Annotated[int, Field(ge=1, le=2000)]
    fecha_vencimiento: DateText
    fecha_primer_pago: DateText = ""
    fecha_completada: DateText = ""
    refinanciada: bool = False


class SingleRequest(BaseModel):
    cutoff: date
    id_contrato: ContractId
    cuotas: Annotated[list[InstallmentInput], Field(min_length=1, max_length=520)]
    gps_file: UploadedFile | None = None


class BatchRequest(BaseModel):
    cutoff: date
    cuotas: UploadedFile
    gps: UploadedFile | None = None


class Insufficient(BaseModel):
    id_contrato: str
    reasons: list[str]


class PredictionResult(BaseModel):
    id: str | None
    cutoff: date
    model: str
    trained_cutoff: date
    uses_gps: bool
    contracts: int
    scored: int
    in_default: int
    priority_count: int
    insufficient: list[Insufficient]
    warnings: list[str]
    items: list[ContractDetail]


class PredictionInfo(BaseModel):
    ready: bool
    source: Source
    reason: str | None = None
    model: str | None = None
    uses_gps: bool = False
    trained_cutoff: date | None = None
    min_cutoff: date | None = None
    max_cutoff: date | None = None
    min_installments: int = 2
    active_batch: str | None = None
    active_cutoff: date | None = None


class PlanGroup(BaseModel):
    perfil: str
    estrategia: str
    contratos: int
    atrasos_esperados: float
    ejemplos: list[str]


class PlanCase(BaseModel):
    id_contrato: str
    probabilidad: Probability
    dias_atraso: int
    accion: str
    plazo: str


class Plan(BaseModel):
    capacidad: int
    elegibles: int
    fraccion: Probability
    grupos: list[PlanGroup]
    atrasos_esperados_cubiertos: float
    atrasos_esperados_total: float
    alcance_medido_en_validacion: float | None
    alcance_regla_en_validacion: float | None
    mora_vigente: int
    mora_mas_antigua: list[str]
    revision_tecnica_gps: list[str]
    revision_tecnica_total: int
    primeros: list[PlanCase]


class ChatRequest(BaseModel):
    question: ShortText
    id_contrato: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] | None = (
        None
    )
    engine: Engine | None = None


class AgentStep(BaseModel):
    tool: str
    arguments: dict[str, str | float | int | None]
    summary: str


class ChatResponse(BaseModel):
    answer: str
    id_contrato: str | None
    engine: str
    steps: list[AgentStep]
    evidence: list[Evidence]
    recommended_action: Action | None
    limitations: list[str]
    human_review_required: Literal[True] = True
    source: Source


class CuotaGps(BaseModel):
    estado: Literal["observada", "sin reportes", "no consultada"]
    gps_dias_posteriores: int
    senales: dict[str, float | None]
    datos_hasta: date | None = None


class CuotaItem(BaseModel):
    id_contrato: str
    cuota: int
    vencimiento: date
    contactar_el: date
    disponible_desde: date | None = None
    probability: Probability
    rank: int
    prioritized: bool
    pagada_antes: bool
    dias_atraso_actual: int
    factors: list[Factor]
    gps: CuotaGps
    action: Action


class CuotasResponse(BaseModel):
    available: bool
    source: Source | None = None
    corte: date | None = None
    note: str | None = None
    gps_semana_nueva: bool = False
    total: int = 0
    priority_count: int = 0
    expected_late: float = 0
    items: list[CuotaItem] = []


class CuotaDay(BaseModel):
    date: date
    count: int
    expected_late: float


class CuotaPlan(BaseModel):
    available: bool
    capacity: int
    contacts: int = 0
    daily_capacity: int | None = None
    unscheduled: int = 0
    selected: list[CuotaItem] = []
    by_day: list[CuotaDay] = []
    expected_late_covered: float = 0
    share_of_expected: float | None = None
    note: str = ""


class QuotaStrategy(BaseModel):
    name: str
    calls: int
    cuotas: int
    clients: int
    expected_late_covered: float
    hours: float


class QuotaScenario(BaseModel):
    name: str
    effectiveness: Probability
    avoided_per_cycle: float
    value_per_year: float
    cost_first_year: float
    net_first_year: float
    roi: float | None


class QuotaSensitivity(BaseModel):
    amount: float
    effectiveness: Probability
    net_first_year: float


class QuotaCapacity(BaseModel):
    capacity: int
    traditional: float
    grouped: float
    net_moderate: float


class QuotaImpact(BaseModel):
    available: bool
    source: Source | None = None
    capacity: int = 0
    strategies: list[QuotaStrategy] = []
    calls_saved: int = 0
    hours_saved_per_cycle: float = 0
    incremental_covered: float = 0
    break_even_effectiveness: float | None = None
    scenarios: list[QuotaScenario] = []
    sensitivity: list[QuotaSensitivity] = []
    by_capacity: list[QuotaCapacity] = []
    assumptions: list[str] = []
