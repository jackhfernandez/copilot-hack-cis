import type {
  ChatRequest,
  ChatResponse,
  ContractDetail,
  BatchRequest,
  ContractQueue,
  CuotaPlan,
  CuotasResponse,
  QuotaImpact,
  QuotaImpactRequest,
  Health,
  Impact,
  ImpactRequest,
  ModelMetrics,
  Plan,
  Portfolio,
  PredictionInfo,
  PredictionResult,
  Review,
  ReviewRequest,
  SingleRequest,
} from "@/types/api"

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, init)
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(typeof error?.detail === "string" ? error.detail : `Error de API (${response.status}).`)
  }
  return response.json()
}

function post<T>(path: string, body: unknown, signal?: AbortSignal) {
  return request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  })
}

export const api = {
  health: (signal?: AbortSignal) => request<Health>("/health", { signal }),
  portfolio: (signal?: AbortSignal) => request<Portfolio>("/portfolio", { signal }),
  contracts: (signal?: AbortSignal) => request<ContractQueue>("/contracts", { signal }),
  contract: (id: string, signal?: AbortSignal, gps = false) =>
    request<ContractDetail>(`/contracts/${encodeURIComponent(id)}${gps ? "?gps=true" : ""}`, { signal }),
  review: (id: string, payload: ReviewRequest) =>
    post<Review>(`/contracts/${encodeURIComponent(id)}/review`, payload),
  metrics: (signal?: AbortSignal) => request<ModelMetrics>("/models/metrics", { signal }),
  impact: (payload: ImpactRequest, signal?: AbortSignal) => post<Impact>("/impact", payload, signal),
  chat: (payload: ChatRequest) => post<ChatResponse>("/agent/chat", payload),
  predictInfo: (signal?: AbortSignal) => request<PredictionInfo>("/predict/info", { signal }),
  predictSingle: (payload: SingleRequest) => post<PredictionResult>("/predict/single", payload),
  predictBatch: (payload: BatchRequest) => post<PredictionResult>("/predict/batch", payload),
  activateBatch: (id: string) => post<PredictionInfo>(`/predict/batch/${encodeURIComponent(id)}/activate`, {}),
  resetBatch: () => post<PredictionInfo>("/predict/reset", {}),
  templateUrl: (kind: "cuotas" | "gps", example: boolean) => `/api/predict/template/${kind}${example ? "?ejemplo=true" : ""}`,
  batchExportUrl: (id: string) => `/api/predict/batch/${encodeURIComponent(id)}/export`,
  plan: (capacity: number | null, signal?: AbortSignal) =>
    request<Plan>(`/plan${capacity ? `?capacity=${capacity}` : ""}`, { signal }),
  cuotas: (signal?: AbortSignal) => request<CuotasResponse>("/cuotas", { signal }),
  cuotaPlan: (capacity: number, daily: number | null, signal?: AbortSignal) =>
    request<CuotaPlan>(`/cuotas/plan?capacity=${capacity}${daily ? `&daily=${daily}` : ""}`, { signal }),
  cuotaExportUrl: (capacity: number, daily: number | null) =>
    `/api/cuotas/export?capacity=${capacity}${daily ? `&daily=${daily}` : ""}`,
  quotaImpact: (values: QuotaImpactRequest, signal?: AbortSignal) =>
    request<QuotaImpact>(
      `/cuotas/impacto?${new URLSearchParams(Object.entries(values).map(([k, v]) => [k, String(v)]))}`,
      { signal },
    ),
  reportUrl: "/api/report/export",
  predictionsUrl: "/api/predictions/export",
  alertsUrl: "/api/alerts/export",
  rankingUrl: "/api/ranking/export",
}
