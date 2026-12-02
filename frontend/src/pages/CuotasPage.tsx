import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { CalendarDays, Download } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router-dom"
import { CardTitle, PageHeading, ProbabilityBar, ProvenanceNotice, QueryState, Stat } from "@/components/PageElements"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { cn, number, percent, shortDate } from "@/lib/utils"
import { api } from "@/services/api"
import type { CuotaItem } from "@/types/api"

function Reason({ item }: { item: CuotaItem }) {
  const rising = item.factors.filter((factor) => factor.direction === "aumenta").slice(0, 2)
  if (item.pagada_antes) return <span className="text-xs text-emerald-800">Cuota ya pagada por adelantado</span>
  if (!rising.length) return <span className="text-xs text-muted-foreground">Sin factores que eleven el riesgo</span>
  return <span className="text-xs leading-relaxed">{rising.map((factor) => factor.detail).join(" ")}</span>
}

function GpsTag({ item }: { item: CuotaItem }) {
  const text = { observada: "Con señal", "sin reportes": "Sin reportes (no implica inactividad)", "no consultada": "No consultada" }
  return (
    <span className="text-xs text-muted-foreground">
      GPS: {text[item.gps.estado]}{item.gps.gps_dias_posteriores > 0 ? ` · +${item.gps.gps_dias_posteriores} d tras el corte` : ""}
    </span>
  )
}

export default function CuotasPage() {
  const [capacity, setCapacity] = useState(20)
  const [daily, setDaily] = useState<number | null>(null)
  const all = useQuery({ queryKey: ["cuotas"], queryFn: ({ signal }) => api.cuotas(signal) })
  const plan = useQuery({
    queryKey: ["cuotas-plan", capacity, daily],
    queryFn: ({ signal }) => api.cuotaPlan(capacity, daily, signal),
    placeholderData: keepPreviousData,
  })
  const data = all.data
  const top = Math.max(1, ...(plan.data?.by_day.map((day) => day.count) ?? [1]))

  return (
    <div className="space-y-5">
      <PageHeading eyebrow="Regla oficial por cuota" title="Cuotas y calendario de cobranza"
        description="Cobranzas gestiona cuotas con fecha de vencimiento: aquí se ve cuál puede fallar y cuándo conviene actuar. Toda gestión requiere revisión humana."
        action={data?.available && (
          <Button asChild><a href={api.cuotaExportUrl(capacity, daily)}><Download aria-hidden /> Exportar plan ({capacity} contactos)</a></Button>
        )} />
      <QueryState pending={all.isPending} error={all.error} retry={() => all.refetch()} />
      {data && !data.available && (
        <Card className="p-6 text-sm">Aún no hay predicciones por cuota. Ejecuta <code>.\datos.ps1 cuotas</code> (real) o <code>.\run.ps1 -Regenerar</code> (demostración).</Card>
      )}
      {data?.available && (
        <>
          <ProvenanceNotice />
          <p className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950">{data.note}</p>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Cuotas puntuadas" value={data.total} hint={`Corte ${data.corte ? shortDate(data.corte) : ""}; vencen en los 14 días siguientes`} />
            <Stat label="Cuotas prioritarias (20%)" value={data.priority_count} tone="warning" hint="Mayor riesgo, sin contar las ya pagadas" />
            <Stat label="Atrasos esperados" value={number(data.expected_late, 1)} tone="primary" hint="Suma de probabilidades (estimación)" />
            <Stat label="GPS de la semana posterior" value={data.gps_semana_nueva ? "Incluido" : "No usado"}
              hint="Solo GPS estrictamente anterior al vencimiento de cada cuota" />
          </div>

          <Card className="p-5">
            <CardTitle title="Calendario de gestión"
              hint="Una gestión por cliente, agendada 3 días antes del primer vencimiento (nunca antes del corte) y dentro de tu capacidad diaria"
              action={<div className="flex flex-wrap gap-4">
                <label className="flex items-center gap-2 text-sm font-semibold">
                  Contactos
                  <input type="number" min={1} max={500} value={capacity} className="field w-24"
                    onChange={(event) => setCapacity(Math.max(1, Math.min(500, Number(event.target.value) || 1)))} />
                </label>
                <label className="flex items-center gap-2 text-sm font-semibold">
                  Tope diario
                  <input type="number" min={1} max={500} value={daily ?? ""} placeholder="sin tope" className="field w-28"
                    onChange={(event) => setDaily(event.target.value ? Math.max(1, Math.min(500, Number(event.target.value))) : null)} />
                </label></div>
              } />
            {plan.data?.available && (
              <>
                <p className="mb-3 text-sm">
                  Con {plan.data.contacts} contactos ({plan.data.selected.length} cuotas){plan.data.unscheduled > 0 ? `, ${plan.data.unscheduled} sin día disponible` : ""} se cubren <strong>{number(plan.data.expected_late_covered, 1)}</strong> atrasos esperados
                  {plan.data.share_of_expected !== null && <> (<strong>{percent(plan.data.share_of_expected, 0)}</strong> del total estimado)</>}.
                  Es una estimación del modelo, no un resultado observado.
                </p>
                <ul className="space-y-2" aria-label="Contactos por día">
                  {plan.data.by_day.map((day) => (
                    <li key={day.date} className="grid grid-cols-[6rem_1fr_auto] items-center gap-3 text-sm">
                      <span className="flex items-center gap-1.5 font-semibold"><CalendarDays className="size-4 text-primary" aria-hidden />{shortDate(day.date)}</span>
                      <span className="h-2.5 rounded-r bg-muted" aria-hidden>
                        <span className="block h-full rounded-r bg-primary" style={{ width: `${(day.count / top) * 100}%` }} />
                      </span>
                      <span className="tabular-nums text-muted-foreground">{day.count} cuotas · ≈{number(day.expected_late, 1)} atrasos</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </Card>

          <Card>
            <div className="border-b border-border p-4"><CardTitle title="Cuotas del plan" hint="Ordenadas por fecha de contacto; abre el contrato para ver evidencia y guion" /></div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[920px] text-left text-sm">
                <thead className="section-label border-b border-border">
                  <tr>{["Contacto", "Contrato · cuota", "Vence", "Riesgo", "Motivo", "Gestión sugerida"].map((title) => <th key={title} className="px-4 py-3 font-bold">{title}</th>)}</tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {plan.data?.selected.map((item) => (
                    <tr key={`${item.id_contrato}-${item.cuota}`} className="align-top hover:bg-muted/50">
                      <td className="px-4 py-3 whitespace-nowrap font-semibold">{shortDate(item.contactar_el)}</td>
                      <td className="px-4 py-3">
                        <Link className="font-bold text-primary hover:underline" to={`/contratos/${item.id_contrato}`}>{item.id_contrato}</Link>
                        <span className="block text-xs text-muted-foreground">Cuota {item.cuota}</span>
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">{shortDate(item.vencimiento)}</td>
                      <td className="px-4 py-3"><ProbabilityBar value={item.probability} /></td>
                      <td className="max-w-sm px-4 py-3"><Reason item={item} /><GpsTag item={item} /></td>
                      <td className={cn("px-4 py-3")}>{item.action.titulo}<span className="block text-xs text-muted-foreground">{item.action.canal}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </div>
  )
}
