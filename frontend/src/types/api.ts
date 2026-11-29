// Contrato sincronizado con backend/app/schemas.py
export type Source = "simulado" | "real"
export type Coverage = "observada" | "sin reportes" | "no consultada" | "no disponible"
export type RiskLevel = "en mora" | "alto" | "medio" | "bajo"
export type Decision = "aprobada" | "ajustada" | "descartada"
export type Engine = "auto" | "local" | "ollama"
export type FeatureSet = "pagos" | "pagos_gps"

export interface Health {
  status: "ok"
  millennium_mode: "mock" | "http"
  ai_provider: string
  model_ready: boolean
}

export interface Evidence {
  source: "Pagos" | "GPS" | "Modelo" | "Política" | "Cartera"
  label: string
  detail: string
}

export interface Factor {
  feature: string
  group: "pagos" | "actividad" | "senal"
  label: string
  direction: "aumenta" | "reduce"
  detail: string
  weight: number
}

export interface SignalQuality {
  status: Coverage
  observed_days: number | null
  queried_days: number | null
  window_days: number
  note: string | null
}

export interface ActivityDay {
  date: string
  state: "reportado" | "sin señal" | "no consultado"
  km: number | null
  active_hours: number | null
}

export interface Action {
  code: string
  titulo: string
  canal: string
  plazo: string
  guion: string
  requires_human_review: true
}

export interface ReviewRequest {
  decision: Decision
  note: string
}

export interface Review extends ReviewRequest {
  action_code: string
  reviewed_at: string
}

export interface ContractSummary {
  id_contrato: string
  fecha_corte: string
  rank: number
  probability: number | null
  risk_level: RiskLevel
  prioritized: boolean
  alert_reason: string
  recommended_action: string
  action_channel: string
  action_deadline: string
  gps_status: Coverage
  days_overdue: number
  overdue_installments: number
  review: Review | null
  source: Source
}

export interface ContractDetail extends ContractSummary {
  next_due_date: string | null
  factors: Factor[]
  evidence: Evidence[]
  gps: SignalQuality
  series: ActivityDay[]
  payments: { due_date: string; days_late: number }[]
  action: Action
  signals: Record<string, number | null>
}

export interface ContractQueue {
  total: number
  priority_count: number
  priority_fraction: number
  cutoff: string
  items: ContractSummary[]
  source: Source
  has_model: boolean
  label_source: string | null
  evaluation_source: string | null
}

export interface Count {
  label: string
  count: number
}

export interface Portfolio {
  source: Source
  cutoff: string
  has_model: boolean
  total: number
  priority_count: number
  in_default: number
  early_overdue: number
  expected_new_defaults: number | null
  expected_in_priority: number | null
  without_signal: number
  reviewed: number
  levels: Count[]
  histogram: Count[]
  drivers: Count[]
  actions: Count[]
}

export interface Scores {
  recall_at_20: number | null
  precision_at_20: number | null
  average_precision: number | null
  roc_auc: number | null
  brier: number
  rows: number
  positives: number
}

export interface ModelReport {
  source: Source
  cutoff: string
  generated_at: string
  label_source: string
  evaluation_source: string
  selected: { model: string; feature_set: FeatureSet }
  table: { model: string; family: string; feature_set: FeatureSet; development: Scores; test: Scores }[]
  heuristic: { development: Scores; test: Scores }
  weekly: {
    cutoff: string
    period: "desarrollo" | "prueba"
    positives: number
    baseline_recall: number
    advanced_recall: number
  }[]
  gps_comparison: {
    model: string
    family: string
    pagos: { development: Scores; test: Scores; all: Scores }
    pagos_gps: { development: Scores; test: Scores; all: Scores }
    interval: { low: number; high: number; rounds: number } | null
    by_model: { model: string; delta: number }[]
  }
  development_cutoffs: string[]
  test_cutoffs: string[]
  data: {
    contracts: number
    installments: number
    labeled_rows: number
    positives: number
    contracts_with_gps: number
    gps_vehicle_days: number
    gps_queried_days: number
  }
  quality: {
    feature: string
    group: "pagos" | "gps"
    missing: number
    unique: number
    issues: string[]
    mean_positive: number | null
    mean_negative: number | null
    standardized_difference: number | null
  }[]
  findings: { title: string; detail: string }[]
}

export interface ModelMetrics {
  status: "disponible" | "pendiente"
  source: Source
  report: ModelReport | null
}

export interface ImpactRequest {
  amount_per_case: number
  effectiveness: number
  cost_per_contact: number
}

export interface Impact {
  source: Source
  contacts: number
  expected_new_defaults: number
  scenarios: {
    name: string
    recall: number
    reached: number
    avoided: number
    protected_amount: number
    cost: number
    net: number
  }[]
  assumptions: string[]
}

export interface ChatRequest {
  question: string
  id_contrato?: string | null
  engine?: Engine | null
}

export interface ChatResponse {
  answer: string
  id_contrato: string | null
  engine: string
  steps: { tool: string; arguments: Record<string, string | number | null>; summary: string }[]
  evidence: Evidence[]
  recommended_action: Action | null
  limitations: string[]
  human_review_required: true
  source: Source
}
