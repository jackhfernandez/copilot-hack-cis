import type {
  ChatRequest,
  ChatResponse,
  ContractDetail,
  ContractQueue,
  Health,
  Impact,
  ImpactRequest,
  ModelMetrics,
  Portfolio,
  Review,
  ReviewRequest,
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
  predictionsUrl: "/api/predictions/export",
  alertsUrl: "/api/alerts/export",
  rankingUrl: "/api/ranking/export",
}
