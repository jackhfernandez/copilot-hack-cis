import { useQuery } from "@tanstack/react-query"
import {
  ArrowDown, ArrowRight, CalendarDays, ChevronLeft, ChevronRight,
  ClipboardList, ListFilter, Search, Target,
} from "lucide-react"
import { useState } from "react"
import { Link } from "react-router-dom"
import { DemoNotice, PageHeading, QueryState } from "@/components/PageElements"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { cn, percent, shortDate } from "@/lib/utils"
import { api } from "@/services/api"

const pageSize = 8

export function RiskQueuePage() {
  const query = useQuery({ queryKey: ["contracts"], queryFn: ({ signal }) => api.contracts(signal) })
  const [search, setSearch] = useState("")
  const [priority, setPriority] = useState("todos")
  const [product, setProduct] = useState("")
  const [page, setPage] = useState(1)

  const queue = query.data
  const real = queue?.source === "real"
  const productOptions = [...new Set(queue?.items.flatMap(({ product }) => product ? [product] : []))].sort()
  const filtered = queue?.items.filter((contract) =>
    contract.id_contrato.toLowerCase().includes(search.trim().toLowerCase())
    && (priority !== "priorizados" || contract.prioritized)
    && (!product || contract.product === product),
  ) ?? []
  const lastPage = Math.max(1, Math.ceil(filtered.length / pageSize))
  const currentPage = Math.min(page, lastPage)
  const offset = (currentPage - 1) * pageSize
  const cutoff = queue?.items[0]?.fecha_corte

  return (
    <div className="space-y-5">
      <PageHeading
        title="Bandeja de riesgo"
        description={real
          ? "Revisa contratos con cuotas vencidas según el historial disponible al corte."
          : "Prioriza contratos que podrían alcanzar 7 o más días de atraso en los próximos 14 días."}
        action={cutoff && (
          <span className="inline-flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-2 text-sm text-muted-foreground">
            <CalendarDays className="size-4" aria-hidden /> Corte: {shortDate(cutoff)}, {cutoff.slice(0, 4)}
          </span>
        )}
      />
      {real && (
        <p className="rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-950">
          <strong>Cuotas y pagos del reto.</strong> El orden refleja atrasos observados al corte; aún no hay probabilidades validadas.
        </p>
      )}
      {queue?.source === "simulado" && (
        <DemoNotice>Explora el flujo con puntajes ilustrativos; no se evalúan contratos reales.</DemoNotice>
      )}
      <QueryState pending={query.isPending} error={query.error} retry={() => void query.refetch()} />
      {queue && (
        <>
          <div className="grid gap-4 sm:grid-cols-3">
            <Card className="p-4 sm:p-5">
              <p className="flex items-center gap-2 text-sm font-semibold text-muted-foreground">
                <ClipboardList className="size-4 text-primary" aria-hidden /> {real ? "Contratos en la fuente" : "Contratos evaluados"}
              </p>
              <p className="mt-2 text-3xl font-bold tabular-nums">{queue.total}</p>
              <p className="mt-1 text-xs text-muted-foreground">{real ? "Excel de cuotas y pagos" : "En el corte de demostración"}</p>
            </Card>
            <Card className="border-blue-200 bg-blue-50/70 p-4 sm:p-5">
              <p className="flex items-center gap-2 text-sm font-semibold text-primary">
                <Target className="size-4" aria-hidden /> Contratos priorizados
              </p>
              <p className="mt-2 text-3xl font-bold text-blue-900 tabular-nums">{queue.priority_count}</p>
              <p className="mt-1 text-xs text-blue-800">
                {real ? `Hasta el ${percent(queue.priority_fraction)} del corte, según atraso observado`
                  : `${percent(queue.priority_fraction)} con mayor riesgo`}
              </p>
            </Card>
            <Card className="p-4 sm:p-5">
              <p className="flex items-center gap-2 text-sm font-semibold text-muted-foreground">
                <CalendarDays className="size-4 text-primary" aria-hidden /> {real ? "Modelo predictivo" : "Horizonte de alerta"}
              </p>
              {real ? (
                <>
                  <p className="mt-2 text-2xl font-bold">En validación</p>
                  <p className="mt-1 text-xs text-muted-foreground">Priorización operativa por historial</p>
                </>
              ) : (
                <>
                  <p className="mt-2 text-3xl font-bold tabular-nums">14 <span className="text-lg">días</span></p>
                  <p className="mt-1 text-xs text-muted-foreground">Umbral: 7 días de atraso</p>
                </>
              )}
            </Card>
          </div>

          <Card className="overflow-hidden">
            <div className="flex flex-wrap items-end justify-between gap-4 p-4 sm:p-5">
              <div>
                <h2 className="text-lg font-bold">Cola de revisión</h2>
                <p className="mt-1 text-sm text-muted-foreground">
                  {real ? "Ordenada por antigüedad y número de cuotas vencidas." : "Ordenada por probabilidad estimada de atraso."}
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <div className="relative">
                  <label className="sr-only" htmlFor="contract-search">Buscar contrato</label>
                  <Search className="pointer-events-none absolute top-3 left-3 size-4 text-muted-foreground" aria-hidden />
                  <input id="contract-search" className="field w-full pl-9 sm:w-44" value={search} placeholder="Buscar contrato"
                    onChange={(event) => { setSearch(event.target.value); setPage(1) }} />
                </div>
                <div className="relative">
                  <label className="sr-only" htmlFor="priority-filter">Prioridad</label>
                  <ListFilter className="pointer-events-none absolute top-3 left-3 size-4 text-muted-foreground" aria-hidden />
                  <select id="priority-filter" className="field pl-9" value={priority}
                    onChange={(event) => { setPriority(event.target.value); setPage(1) }}>
                    <option value="todos">Todas las prioridades</option>
                    <option value="priorizados">Solo priorizados</option>
                  </select>
                </div>
                {productOptions.length > 0 && <div>
                  <label className="sr-only" htmlFor="product-filter">Producto</label>
                  <select id="product-filter" className="field" value={product}
                    onChange={(event) => { setProduct(event.target.value); setPage(1) }}>
                    <option value="">Todos los productos</option>
                    {productOptions.map((option) => <option key={option}>{option}</option>)}
                  </select>
                </div>}
              </div>
            </div>
            <div className="relative overflow-x-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
              role="region" aria-label="Tabla de contratos" tabIndex={0}>
              <table className="w-full min-w-[690px] text-left text-sm">
                <caption className="sr-only">{real ? "Contratos ordenados por atraso observado" : "Contratos ordenados por probabilidad de atraso descendente"}</caption>
                <thead className="border-y border-border bg-muted/70 text-xs font-semibold text-muted-foreground">
                  <tr>
                    <th scope="col" className="px-4 py-3 sm:px-5">Contrato</th>
                    <th scope="col" aria-sort="descending" className="px-3 py-3">
                      <span className="flex items-center gap-1">{real ? "Atraso observado" : "Prob. de atraso"} <ArrowDown className="size-3" aria-hidden /></span>
                    </th>
                    <th scope="col" className="px-3 py-3">Motivo principal</th>
                    <th scope="col" className="px-3 py-3">Acción recomendada</th>
                    <th scope="col"><span className="sr-only">Ver detalle</span></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {filtered.slice(offset, offset + pageSize).map((contract) => (
                    <tr key={contract.id_contrato} className="hover:bg-muted/30">
                      <th scope="row" className="px-4 py-3 font-normal sm:px-5">
                        <Link to={`/contratos/${contract.id_contrato}`} className="font-bold text-primary hover:underline">
                          {contract.id_contrato}
                        </Link>
                        {contract.product && <span className="mt-0.5 block text-xs text-muted-foreground">{contract.product}</span>}
                      </th>
                      <td className="min-w-36 px-3 py-3">
                        <span className="font-bold tabular-nums">
                          {contract.probability !== null
                            ? percent(contract.probability)
                            : `${contract.oldest_days_overdue ?? 0} días`}
                        </span>
                        {contract.prioritized && (
                          <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-950">Prioridad</span>
                        )}
                        {contract.probability !== null ? (
                          <div className="mt-1.5 h-1 w-20 overflow-hidden rounded-full bg-muted" aria-hidden>
                            <div className={cn("h-full rounded-full", contract.prioritized ? "bg-amber-500" : "bg-blue-400")}
                              style={{ width: `${contract.probability * 100}%` }} />
                          </div>
                        ) : (
                          <span className="mt-0.5 block text-xs text-muted-foreground">{contract.overdue_installments} sin completar</span>
                        )}
                      </td>
                      <td className="px-3 py-3 font-medium">{contract.alert_reason}</td>
                      <td className="max-w-64 px-3 py-3 text-muted-foreground">{contract.recommended_action}</td>
                      <td className="pr-3 sm:pr-4">
                        <Button asChild variant="ghost" className="size-8 p-0">
                          <Link aria-label={`Ver detalle de ${contract.id_contrato}`} to={`/contratos/${contract.id_contrato}`}>
                            <ArrowRight aria-hidden />
                          </Link>
                        </Button>
                      </td>
                    </tr>
                  ))}
                  {!filtered.length && (
                    <tr><td colSpan={5} className="p-8 text-center text-muted-foreground">No hay contratos que coincidan con los filtros.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border px-4 py-3 text-xs text-muted-foreground sm:px-5">
              <p aria-live="polite">{filtered.length ? `${offset + 1}–${Math.min(offset + pageSize, filtered.length)} de ${filtered.length}` : "0"} contratos</p>
              <div className="flex items-center gap-2">
                <Button variant="outline" className="size-8 p-0" aria-label="Página anterior"
                  disabled={currentPage === 1} onClick={() => setPage(currentPage - 1)}><ChevronLeft aria-hidden /></Button>
                <span>{currentPage} / {lastPage}</span>
                <Button variant="outline" className="size-8 p-0" aria-label="Página siguiente"
                  disabled={currentPage === lastPage} onClick={() => setPage(currentPage + 1)}><ChevronRight aria-hidden /></Button>
              </div>
            </div>
          </Card>
        </>
      )}
    </div>
  )
}
