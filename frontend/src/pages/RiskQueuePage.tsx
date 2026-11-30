import { useQuery } from "@tanstack/react-query"
import { Download, Search } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router-dom"
import { PageHeading, ProbabilityBar, ProvenanceNotice, QueryState, ReviewBadge, RiskBadge } from "@/components/PageElements"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { cn } from "@/lib/utils"
import { api } from "@/services/api"
import type { ContractSummary } from "@/types/api"

const PAGE = 20
const VIEWS: Record<string, { label: string; match: (item: ContractSummary) => boolean }> = {
  alerta: { label: "Alerta preventiva", match: (item) => item.prioritized },
  mora: { label: "En mora", match: (item) => item.risk_level === "en mora" },
  todos: { label: "Todos", match: () => true },
}

export function RiskQueuePage() {
  const query = useQuery({ queryKey: ["contracts"], queryFn: ({ signal }) => api.contracts(signal) })
  const [view, setView] = useState("alerta")
  const [search, setSearch] = useState("")
  const [pendingOnly, setPendingOnly] = useState(false)
  const [page, setPage] = useState(0)
  const items = query.data?.items ?? []
  const filtered = items
    .filter(VIEWS[view].match)
    .filter((item) => item.id_contrato.toLowerCase().includes(search.trim().toLowerCase()))
    .filter((item) => !pendingOnly || !item.review)
  if (view === "mora") filtered.sort((a, b) => b.days_overdue - a.days_overdue)
  const pages = Math.max(1, Math.ceil(filtered.length / PAGE))
  const current = Math.min(page, pages - 1)
  const visible = filtered.slice(current * PAGE, (current + 1) * PAGE)

  return (
    <div className="space-y-5">
      <PageHeading title="Bandeja de gestión"
        description="Separa la prevención (aún se puede evitar el atraso) de la mora vigente. Abre un contrato para ver evidencia, guion y registrar tu decisión."
        action={query.data?.has_model && (
          <div className="flex flex-wrap gap-2">
            <Button asChild variant="outline"><a href={api.rankingUrl}><Download aria-hidden /> Ranking top 20%</a></Button>
            <Button asChild variant="outline"><a href={api.alertsUrl}><Download aria-hidden /> Exportar alertas</a></Button>
          </div>
        )} />
      <QueryState pending={query.isPending} error={query.error} retry={() => query.refetch()} />
      {query.data && (
        <>
          <ProvenanceNotice />
          <Card>
            <div className="flex flex-wrap items-center gap-3 border-b border-border p-4">
              <div className="flex rounded-lg bg-muted p-1" role="group" aria-label="Vista">
                {Object.entries(VIEWS).map(([key, option]) => (
                  <button key={key} type="button" aria-pressed={view === key}
                    onClick={() => { setView(key); setPage(0) }}
                    className={cn("rounded-md px-3 py-1.5 text-sm font-semibold text-muted-foreground", view === key && "bg-card text-foreground shadow-xs")}>
                    {option.label} <span className="tabular-nums">({items.filter(option.match).length})</span>
                  </button>
                ))}
              </div>
              <label className="relative min-w-48 flex-1">
                <Search className="pointer-events-none absolute top-3 left-3 size-4 text-muted-foreground" aria-hidden />
                <input className="field w-full pl-9" placeholder="Buscar contrato" aria-label="Buscar contrato"
                  value={search} onChange={(event) => { setSearch(event.target.value); setPage(0) }} />
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={pendingOnly} onChange={(event) => { setPendingOnly(event.target.checked); setPage(0) }} />
                Solo sin revisar
              </label>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[900px] text-left text-sm">
                <thead className="section-label border-b border-border">
                  <tr>
                    {["Contrato", "Riesgo a 14 días", "Nivel", "Atraso", "Motivo", "Gestión sugerida", "Revisión"].map((title) => (
                      <th key={title} scope="col" className="px-4 py-3 font-bold">{title}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {visible.map((item) => (
                    <tr key={item.id_contrato} className="align-top hover:bg-muted/50">
                      <td className="px-4 py-3">
                        <Link className="font-bold text-primary hover:underline" to={`/contratos/${item.id_contrato}`}>{item.id_contrato}</Link>
                        <span className="block text-xs text-muted-foreground">GPS: {item.gps_status}</span>
                      </td>
                      <td className="px-4 py-3">
                        {item.risk_level === "en mora"
                          ? <span className="text-xs text-muted-foreground">Ya en mora</span>
                          : <ProbabilityBar value={item.probability} />}
                      </td>
                      <td className="px-4 py-3"><RiskBadge level={item.risk_level} /></td>
                      <td className="px-4 py-3 tabular-nums whitespace-nowrap">{item.days_overdue} d</td>
                      <td className="max-w-xs px-4 py-3 text-xs leading-relaxed">{item.alert_reason}</td>
                      <td className="px-4 py-3">{item.recommended_action}<span className="block text-xs text-muted-foreground">{item.action_channel} · {item.action_deadline}</span></td>
                      <td className="px-4 py-3"><ReviewBadge decision={item.review?.decision} /></td>
                    </tr>
                  ))}
                  {!visible.length && (
                    <tr><td colSpan={7} className="px-4 py-10 text-center text-muted-foreground">No hay contratos con esos filtros.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
            <div className="flex items-center justify-between gap-3 border-t border-border p-3 text-sm">
              <span className="text-muted-foreground">{filtered.length} contratos · página {current + 1} de {pages}</span>
              <span className="flex gap-2">
                <Button variant="outline" disabled={current === 0} onClick={() => setPage(current - 1)}>Anterior</Button>
                <Button variant="outline" disabled={current >= pages - 1} onClick={() => setPage(current + 1)}>Siguiente</Button>
              </span>
            </div>
          </Card>
        </>
      )}
    </div>
  )
}
