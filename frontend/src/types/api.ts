export type Source = "simulado" | "real"

export type Coverage = "suficiente" | "limitada" | "sin señal" | "observada"
  | "sin reportes" | "no consultada" | "no disponible"

export interface Health {
  status: "ok"
  millennium_mode: "mock" | "http"
  ai_provider: string
}

export interface Evidence {
  source: "Pagos" | "GPS"
  label: string
  detail: string
}

export interface ContractSummary {
  id_contrato: string
  product: string | null
  fecha_corte: string
  probability: number | null
  prioritized: boolean
  alert_reason: string
  recommended_action: string
  gps_status: Coverage
  overdue_installments: number | null
  oldest_days_overdue: number | null
  source: Source
}

export interface ContractQueue {
  total: number
  priority_count: number
  priority_fraction: number
  items: ContractSummary[]
  source: Source
}

export interface ContractDetail extends ContractSummary {
  next_due_date: string | null
  tracker_model: string | null
  factors: { label: string; direction: "aumenta" | "reduce"; detail: string }[]
  evidence: Evidence[]
  gps: { status: Coverage; observed_days: number | null; window_days: number; note: string | null }
  payments: { due_date: string; days_late: number }[]
}

export interface DemoMetrics {
  status: "demostracion"
  source: "simulado"
  baseline_recall: number
  advanced_recall: number
  delta: number
  weekly: { cutoff: string; baseline_recall: number; advanced_recall: number }[]
  example_signals: string[]
}

export type ModelMetrics = DemoMetrics | {
  status: "pendiente"
  source: "real"
  baseline_recall: null
  advanced_recall: null
  delta: null
  weekly: []
  example_signals: []
}

export interface ChatRequest {
  id_contrato: string
  question: string
}

export interface ChatResponse {
  risk_summary: string
  alert_reason: string
  evidence: Evidence[]
  recommended_action: string
  limitations: string[]
  human_review_required: true
  source: Source
}
