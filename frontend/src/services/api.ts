import type { ChatRequest, ChatResponse, ContractDetail, ContractQueue, Health, ModelMetrics } from "@/types/api"

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, init)
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(typeof error?.detail === "string" ? error.detail : `Error de API (${response.status}).`)
  }
  return response.json()
}

export const api = {
  health: (signal?: AbortSignal) => request<Health>("/health", { signal }),
  contracts: (signal?: AbortSignal) => request<ContractQueue>("/contracts", { signal }),
  contract: (id: string, signal?: AbortSignal, gps = false) =>
    request<ContractDetail>(`/contracts/${encodeURIComponent(id)}${gps ? "?gps=true" : ""}`, { signal }),
  metrics: (signal?: AbortSignal) => request<ModelMetrics>("/models/metrics", { signal }),
  chat: (payload: ChatRequest) =>
    request<ChatResponse>("/copilot/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  exportUrl: "/api/predictions/export",
}
