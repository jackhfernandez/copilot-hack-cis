import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowDownRight, ArrowLeft, ArrowUpRight, Radio, ShieldCheck } from "lucide-react"
import { useState } from "react"
import { Link, useParams } from "react-router-dom"
import { Bar, BarChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"
import { CopilotPanel } from "@/components/CopilotPanel"
import { CardTitle, PageHeading, ProvenanceNotice, QueryState, ReviewBadge, RiskBadge } from "@/components/PageElements"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { chart, cn, percent, shortDate } from "@/lib/utils"
import { api } from "@/services/api"
import type { ContractDetail, Decision, Factor } from "@/types/api"

function Factors({ factors }: { factors: Factor[] }) {
  if (!factors.length) {
    return <p className="text-sm text-muted-foreground">Sin modelo entrenado: la prioridad se basa solo en cuotas vencidas.</p>
  }
  const top = Math.max(...factors.map((factor) => factor.weight))
  return (
    <ul className="space-y-3">
      {factors.map((factor) => {
        const up = factor.direction === "aumenta"
        const Icon = up ? ArrowUpRight : ArrowDownRight
        return (
          <li key={factor.feature}>
            <div className="flex items-start justify-between gap-3 text-sm">
              <span>{factor.detail}</span>
              <span className={cn("flex shrink-0 items-center gap-1 text-xs font-semibold", up ? "text-orange-800" : "text-blue-800")}>
                <Icon className="size-3.5" aria-hidden /> {up ? "Eleva" : "Reduce"}
              </span>
            </div>
            <div className="mt-1.5 h-2 rounded-r bg-muted" aria-hidden>
              <div className="h-full rounded-r" style={{ width: `${(factor.weight / top) * 100}%`, background: up ? chart.secondary : chart.primary }} />
            </div>
          </li>
        )
      })}
    </ul>
  )
}

function Activity({ contract }: { contract: ContractDetail }) {
  const series = contract.series
  if (!series.length) return <p className="text-sm text-muted-foreground">No hay telemetría procesada para este contrato.</p>
  const styles = {
    reportado: "bg-[#2a78d6]",
    "sin señal": "bg-[repeating-linear-gradient(45deg,#8795ab_0_2px,#fff_2px_4px)]",
    "no consultado": "border border-dashed border-slate-300",
  }
  return (
    <>
      <div className="h-52" role="img" aria-label="Kilómetros por día en las últimas ocho semanas">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={series} barCategoryGap={1}>
            <CartesianGrid vertical={false} stroke={chart.grid} />
            <XAxis dataKey="date" tickFormatter={shortDate} tickLine={false} fontSize={11} minTickGap={32} />
            <YAxis width={36} tickLine={false} axisLine={false} fontSize={11} unit="" />
            <Tooltip cursor={{ fill: "#eff3f9" }} labelFormatter={(value) => shortDate(String(value))}
              formatter={(value) => [`${value} km`, "Recorrido"]} />
            <Bar isAnimationActive={false} dataKey="km" fill={chart.primary} radius={[3, 3, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <div className="mt-2 flex gap-px pl-9" aria-hidden>
        {series.map((day) => <span key={day.date} title={`${shortDate(day.date)}: ${day.state}`} className={cn("h-3 flex-1 rounded-[2px]", styles[day.state])} />)}
      </div>
      <div className="mt-2 flex flex-wrap gap-4 text-xs text-muted-foreground">
        {Object.entries(styles).map(([label, style]) => (
          <span key={label} className="flex items-center gap-1.5"><span className={cn("size-3 rounded-[2px]", style)} aria-hidden />Día {label}</span>
        ))}
      </div>
      <p className="mt-2 text-xs text-muted-foreground">Un día sin barra y sin señal no significa que el vehículo no se usó. No se muestran ubicaciones ni horarios individuales.</p>
    </>
  )
}

function ActionCard({ contract }: { contract: ContractDetail }) {
  const client = useQueryClient()
  const [note, setNote] = useState(contract.review?.note ?? "")
  const review = useMutation({
    mutationFn: (decision: Decision) => api.review(contract.id_contrato, { decision, note }),
    onSuccess: () => Promise.all(["contract", "contracts", "portfolio"].map((key) => client.invalidateQueries({ queryKey: [key] }))),
  })
  const { action } = contract
  return (
    <Card className="border-primary/40 p-5">
      <CardTitle title="Gestión recomendada" hint={`${action.canal} · ${action.plazo}`}
        action={<ReviewBadge decision={contract.review?.decision} />} />
      <p className="text-lg font-bold">{action.titulo}</p>
      <p className="mt-2 rounded-lg bg-muted p-3 text-sm leading-relaxed">{action.guion}</p>
      <label className="mt-3 block text-xs font-semibold text-muted-foreground">
        Nota del revisor
        <textarea className="mt-1 w-full rounded-lg border border-border p-2 text-sm font-normal text-foreground" rows={2} maxLength={500}
          value={note} onChange={(event) => setNote(event.target.value)} placeholder="Contexto, cambios o motivo del descarte" />
      </label>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button disabled={review.isPending} onClick={() => review.mutate("aprobada")}>Aprobar</Button>
        <Button variant="outline" disabled={review.isPending || !note.trim()} onClick={() => review.mutate("ajustada")}>Ajustar con nota</Button>
        <Button variant="ghost" disabled={review.isPending} onClick={() => review.mutate("descartada")}>Descartar</Button>
      </div>
      {review.error && <p className="mt-2 text-sm text-red-700" role="alert">{review.error.message}</p>}
      <p className="mt-3 flex items-start gap-1.5 text-xs text-muted-foreground">
        <ShieldCheck className="size-3.5 shrink-0" aria-hidden /> La decisión queda registrada localmente. No se contacta al cliente ni se aplica ninguna sanción.
      </p>
    </Card>
  )
}

export default function ContractPage() {
  const { id = "" } = useParams()
  const query = useQuery({ queryKey: ["contract", id], queryFn: ({ signal }) => api.contract(id, signal) })
  const live = useQuery({
    queryKey: ["contract", id, "gps"],
    queryFn: ({ signal }) => api.contract(id, signal, true),
    enabled: false,
  })
  const contract = query.data
  const health = useQuery({ queryKey: ["health"], queryFn: ({ signal }) => api.health(signal) })
  const liveEvidence = live.data?.evidence.at(-1)

  return (
    <div className="space-y-5">
      <Link to="/bandeja" className="inline-flex items-center gap-2 text-sm font-semibold text-primary hover:underline">
        <ArrowLeft className="size-4" aria-hidden /> Volver a la bandeja
      </Link>
      <PageHeading title={`Contrato ${id}`}
        description={contract ? `Corte ${shortDate(contract.fecha_corte)} · ${contract.next_due_date ? `próximo vencimiento ${shortDate(contract.next_due_date)}` : "sin próximo vencimiento registrado"}` : "Evidencia y gestión sugerida."}
        action={contract && <RiskBadge level={contract.risk_level} />} />
      <QueryState pending={query.isPending} error={query.error} retry={() => query.refetch()} />
      {contract && (
        <>
          <ProvenanceNotice />
          <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
            <div className="space-y-4">
              <Card className="grid gap-4 p-5 sm:grid-cols-[auto_1fr] sm:items-center">
                <div>
                  <p className="section-label">{contract.risk_level === "en mora" ? "Atraso vigente" : "Probabilidad a 14 días"}</p>
                  <p className="text-5xl font-bold tracking-tight">
                    {contract.risk_level === "en mora" ? `${contract.days_overdue} d` : percent(contract.probability)}
                  </p>
                </div>
                <p className="text-sm leading-relaxed sm:border-l sm:border-border sm:pl-4">
                  <strong className="block">{contract.alert_reason}</strong>
                  <span className="text-muted-foreground">Cuotas vencidas abiertas: {contract.overdue_installments} · atraso al corte: {contract.days_overdue} d · posición {contract.rank}</span>
                </p>
                {(contract.uncertainty || contract.data_quality) && (
                  <div className="space-y-1 border-t border-border pt-3 text-xs text-muted-foreground sm:col-span-2">
                    {contract.uncertainty && contract.risk_level !== "en mora" && (
                      <p><strong className="text-foreground">Incertidumbre:</strong> entre {contract.uncertainty.models} modelos cercanos la probabilidad va de {percent(contract.uncertainty.low)} a {percent(contract.uncertainty.high)} (desacuerdo entre modelos, no un intervalo de confianza).</p>
                    )}
                    {contract.data_quality && (
                      <p><strong className="text-foreground">Calidad de datos {contract.data_quality.level}.</strong> {contract.data_quality.notes.join(" ")}</p>
                    )}
                  </div>
                )}
              </Card>
              <Card className="p-5">
                <CardTitle title="Por qué" hint="Factores del modelo para este contrato. Son asociaciones (variables relacionadas pueden compensarse), no causas" />
                <Factors factors={contract.factors} />
              </Card>
              <Card className="p-5">
                <CardTitle title="Uso del vehículo" hint="Kilómetros por día con señal, últimas 8 semanas antes del corte"
                  action={health.data?.live_gps && (
                    <Button variant="outline" disabled={live.isFetching} onClick={() => live.refetch()}>
                      <Radio aria-hidden /> {live.isFetching ? "Consultando…" : "Consultar cobertura GPS"}
                    </Button>
                  )} />
                <Activity contract={contract} />
                {live.error && <p className="mt-2 text-sm text-red-700" role="alert">{live.error.message}</p>}
                {live.data && liveEvidence && <p className="mt-2 rounded-lg bg-muted p-3 text-sm"><strong>{liveEvidence.label}.</strong> {liveEvidence.detail}</p>}
              </Card>
              <Card className="p-5">
                <CardTitle title="Historial de pagos" hint="Días de atraso de las últimas cuotas completadas; la línea marca el umbral de 7 días" />
                {contract.payments.length ? (
                  <div className="h-48" role="img" aria-label={contract.payments.map((p) => `${shortDate(p.due_date)}: ${p.days_late} días`).join(", ")}>
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={contract.payments}>
                        <CartesianGrid vertical={false} stroke={chart.grid} />
                        <XAxis dataKey="due_date" tickFormatter={shortDate} tickLine={false} fontSize={11} minTickGap={24} />
                        <YAxis width={36} allowDecimals={false} tickLine={false} axisLine={false} fontSize={11} domain={[0, (max: number) => Math.max(8, max)]} />
                        <Tooltip cursor={{ fill: "#eff3f9" }} labelFormatter={(value) => `Vencía ${shortDate(String(value))}`} formatter={(value) => [`${value} días`, "Atraso"]} />
                        <ReferenceLine y={7} stroke={chart.critical} strokeDasharray="4 4" />
                        <Bar isAnimationActive={false} dataKey="days_late" fill={chart.primary} radius={[3, 3, 0, 0]} maxBarSize={22} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                ) : <p className="text-sm text-muted-foreground">Sin cuotas completadas antes del corte.</p>}
                <ul className="mt-3 space-y-1 text-sm">
                  {contract.evidence.map((item) => <li key={item.label}><strong>{item.source}:</strong> {item.detail}</li>)}
                </ul>
              </Card>
            </div>
            <div className="space-y-4">
              <ActionCard key={`accion-${contract.id_contrato}`} contract={contract} />
              <CopilotPanel key={`agente-${id}`} contractId={id}
                suggestions={["Analiza este contrato", "¿Por qué está en riesgo?", "¿Qué señales GPS respaldan la alerta?", "¿Qué acción preventiva recomiendas?", "¿Cuáles son las limitaciones?", "Redacta un mensaje"]} />
            </div>
          </div>
        </>
      )}
    </div>
  )
}
