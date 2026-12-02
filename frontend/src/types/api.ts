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
  live_gps: boolean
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
  uncertainty: { low: number; high: number; models: number } | null
  data_quality: { level: "suficiente" | "limitada"; notes: string[] } | null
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

export interface Interval {
  low: number
  high: number
  rounds: number
  share_positive: number | null
}

export interface ModelReport {
  source: Source
  cutoff: string
  generated_at: string
  label_source: string
  evaluation_source: string
  selected: { model: string; feature_set: FeatureSet }
  table: { model: string; family: string; feature_set: FeatureSet; development: Scores; test: Scores }[]
  heuristic: { development: Scores; test: Scores; all: Scores | null }
  operative: { development: Scores; test: Scores; all: Scores } | null
  best_payments: string | null
  diagnostics: { gps_only: { development: Scores; test: Scores } } | null
  nested: { model: Scores; rule: Scores; cutoffs: number } | null
  uncertainty: Record<string, Interval | null>
  calibration: { applied: boolean; brier_before: number | null; brier_after: number | null } | null
  capacity: { fraction: number; model: number; rule: number; payments: number }[]
  ablation: { group: string; features: number; development: Scores; test: Scores }[]
  importance: { feature: string; label: string; group: Factor["group"]; weight: number }[]
  trend: {
    cutoff: string
    contracts: number
    current: number
    early_overdue: number
    in_default: number
    new_default_rate: number | null
    expected_new_defaults: number | null
    observed_new_defaults: number | null
  }[]
  early_delay: {
    rate_late: number
    rate_current: number
    relative_risk: number | null
    interval: { low: number; high: number } | null
    rows_late: number
    rows_current: number
    share_of_rows: number
    share_of_new_defaults: number
    weekly: { cutoff: string; rate_late: number | null; rate_current: number | null }[]
  } | null
  denominators: { strategy: string; eligible_only: number; all_contracts: number; eligible_share_marked: number }[]
  submission: { rows: number; rows_in_default: number; default_mode: string; historical_persistence: number | null } | null
  weekly: {
    cutoff: string
    period: "desarrollo" | "prueba"
    positives: number
    baseline_recall: number
    advanced_recall: number
    rule_recall: number | null
    operative_recall: number | null
  }[]
  gps_comparison: {
    model: string
    family: string
    pagos: { development: Scores; test: Scores; all: Scores }
    pagos_gps: { development: Scores; test: Scores; all: Scores }
    interval: Interval | null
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
    training_rows: number | null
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
  capacity?: number | null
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
    break_even_effectiveness: number | null
  }[]
  assumptions: string[]
}

export interface UploadedFile {
  name: string
  content_base64: string
}

export interface InstallmentInput {
  numero_cuota: number
  fecha_vencimiento: string
  fecha_primer_pago: string
  fecha_completada: string
  refinanciada: boolean
}

export interface SingleRequest {
  cutoff: string
  id_contrato: string
  cuotas: InstallmentInput[]
  gps_file: UploadedFile | null
}

export interface BatchRequest {
  cutoff: string
  cuotas: UploadedFile
  gps: UploadedFile | null
}

export interface PredictionResult {
  id: string | null
  cutoff: string
  model: string
  trained_cutoff: string
  uses_gps: boolean
  contracts: number
  scored: number
  in_default: number
  priority_count: number
  insufficient: { id_contrato: string; reasons: string[] }[]
  warnings: string[]
  items: ContractDetail[]
}

export interface PredictionInfo {
  ready: boolean
  source: Source
  reason: string | null
  model: string | null
  uses_gps: boolean
  trained_cutoff: string | null
  min_cutoff: string | null
  max_cutoff: string | null
  min_installments: number
  active_batch: string | null
  active_cutoff: string | null
}

export interface Plan {
  capacidad: number
  elegibles: number
  fraccion: number
  grupos: { perfil: string; estrategia: string; contratos: number; atrasos_esperados: number; ejemplos: string[] }[]
  atrasos_esperados_cubiertos: number
  atrasos_esperados_total: number
  alcance_medido_en_validacion: number | null
  alcance_regla_en_validacion: number | null
  mora_vigente: number
  mora_mas_antigua: string[]
  revision_tecnica_gps: string[]
  revision_tecnica_total: number
  primeros: { id_contrato: string; probabilidad: number; dias_atraso: number; accion: string; plazo: string }[]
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

export interface CuotaItem {
  id_contrato: string
  cuota: number
  vencimiento: string
  contactar_el: string
  disponible_desde: string | null
  probability: number
  rank: number
  prioritized: boolean
  pagada_antes: boolean
  dias_atraso_actual: number
  factors: Factor[]
  gps: { estado: "observada" | "sin reportes" | "no consultada"; gps_dias_posteriores: number; senales: Record<string, number | null>; datos_hasta: string | null }
  action: Action
}

export interface CuotasResponse {
  available: boolean
  source: Source | null
  corte: string | null
  note: string | null
  gps_semana_nueva: boolean
  total: number
  priority_count: number
  expected_late: number
  items: CuotaItem[]
}

export interface CuotaPlan {
  available: boolean
  capacity: number
  contacts: number
  daily_capacity: number | null
  unscheduled: number
  selected: CuotaItem[]
  by_day: { date: string; count: number; expected_late: number }[]
  expected_late_covered: number
  share_of_expected: number | null
  note: string
}

export interface QuotaImpact {
  available: boolean
  source: Source | null
  capacity: number
  strategies: { name: string; calls: number; cuotas: number; clients: number; expected_late_covered: number; hours: number }[]
  calls_saved: number
  hours_saved_per_cycle: number
  incremental_covered: number
  break_even_effectiveness: number | null
  scenarios: { name: string; effectiveness: number; avoided_per_cycle: number; value_per_year: number; cost_first_year: number; net_first_year: number; roi: number | null }[]
  sensitivity: { amount: number; effectiveness: number; net_first_year: number }[]
  by_capacity: { capacity: number; traditional: number; grouped: number; net_moderate: number }[]
  assumptions: string[]
}

export interface QuotaImpactRequest {
  capacity: number
  minutes: number
  amount: number
  implementation: number
  monthly: number
}
