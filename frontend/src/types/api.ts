export type Coverage = "suficiente" | "limitada" | "sin señal"

export interface Evidence {
  source: "Pagos" | "GPS"
  label: string
  detail: string
}

export interface ContractSummary {
  id_contrato: string
  product: string
  fecha_corte: string
  probability: number
  prioritized: boolean
  alert_reason: string
  recommended_action: string
  gps_status: Coverage
  source: "simulado"
}

export interface ContractQueue {
  total: number
  priority_count: number
  priority_fraction: number
  items: ContractSummary[]
  source: "simulado"
}

export interface ContractDetail extends ContractSummary {
  next_due_date: string
  tracker_model: string
  factors: { label: string; direction: "aumenta" | "reduce"; detail: string }[]
  evidence: Evidence[]
  gps: { status: Coverage; observed_days: number; window_days: number }
  payments: { due_date: string; days_late: number }[]
}

export interface ModelMetrics {
  status: "demostracion"
  source: "simulado"
  baseline_recall: number
  advanced_recall: number
  delta: number
  weekly: { cutoff: string; baseline_recall: number; advanced_recall: number }[]
  example_signals: string[]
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
  source: "simulado"
}
