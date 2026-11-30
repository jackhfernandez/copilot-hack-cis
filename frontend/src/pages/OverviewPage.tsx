import { useQuery } from "@tanstack/react-query"
import { ArrowRight, Download } from "lucide-react"
import { Link } from "react-router-dom"
import { Bar, BarChart, CartesianGrid, LabelList, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"
import { CardTitle, PageHeading, ProbabilityBar, ProvenanceNotice, QueryState, RiskBadge, Stat } from "@/components/PageElements"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { chart, number, percent, shortDate } from "@/lib/utils"
import { api } from "@/services/api"
import type { Count } from "@/types/api"

function Ranking({ rows, empty }: { rows: Count[]; empty: string }) {
  if (!rows.length) return <p className="text-sm text-muted-foreground">{empty}</p>
  const top = Math.max(...rows.map((row) => row.count))
  return (
    <ul className="space-y-2.5">
      {rows.map((row) => (
        <li key={row.label}>
          <div className="flex justify-between gap-3 text-sm">
            <span>{row.label}</span><strong className="tabular-nums">{row.count}</strong>
          </div>
          <div className="mt-1 h-2 rounded-r bg-muted" aria-hidden>
            <div className="h-full rounded-r" style={{ width: `${(row.count / top) * 100}%`, background: chart.primary }} />
          </div>
        </li>
      ))}
    </ul>
  )
}

export default function OverviewPage() {
  const summary = useQuery({ queryKey: ["portfolio"], queryFn: ({ signal }) => api.portfolio(signal) })
  const queue = useQuery({ queryKey: ["contracts"], queryFn: ({ signal }) => api.contracts(signal) })
  const metrics = useQuery({ queryKey: ["metrics"], queryFn: ({ signal }) => api.metrics(signal) })
  const data = summary.data
  const report = metrics.data?.report
  const top = queue.data?.items.filter((item) => item.prioritized).slice(0, 6) ?? []
  const chosen = report?.table.find((row) =>
    row.model === report.selected.model && row.feature_set === report.selected.feature_set)

  return (
    <div className="space-y-5">
      <PageHeading
        title="¿A quién gestionar antes de que se atrase?"
        description={data ? `Corte ${shortDate(data.cutoff)} · Anticipa quién llegará a 7 o más días de atraso en las próximas dos semanas y propone una gestión revisable.` : "Resumen de la cartera."}
        action={data?.has_model && (
          <div className="flex flex-wrap gap-2">
            <Button asChild variant="outline"><a href={api.predictionsUrl}><Download aria-hidden /> CSV de predicciones</a></Button>
            <Button asChild><a href={api.alertsUrl}><Download aria-hidden /> Alertas con motivo y acción</a></Button>
          </div>
        )}
      />
      <QueryState pending={summary.isPending} error={summary.error} retry={() => summary.refetch()} />
      {data && (
        <>
          <ProvenanceNotice />
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Alertas preventivas" value={data.priority_count} tone="warning"
              hint={`Top 20% de los contratos aún prevenibles, de ${data.total} en cartera`} />
            <Stat label="Nuevos atrasos esperados" tone="primary"
              value={data.expected_new_defaults === null ? "n/d" : number(data.expected_new_defaults, 1)}
              hint={data.expected_in_priority === null ? "Requiere modelo validado" : `${number(data.expected_in_priority, 1)} dentro de las alertas (estimado)`} />
            <Stat label="Ya en mora (7+ días)" value={data.in_default} tone="critical"
              hint={`${data.early_overdue} más con atraso de 1 a 6 días`} />
            <Stat label="Gestiones revisadas" value={`${data.reviewed}`}
              hint={`${data.without_signal} contratos sin reportes GPS recientes`} />
          </div>

          <div className="grid gap-4 xl:grid-cols-[1.4fr_1fr]">
            <Card className="p-5">
              <CardTitle title="Casos para empezar hoy" hint="Mayor probabilidad entre quienes todavía se puede prevenir"
                action={<Link to="/bandeja" className="inline-flex items-center gap-1 text-sm font-semibold text-primary hover:underline">Ver bandeja <ArrowRight className="size-4" aria-hidden /></Link>} />
              <ul className="divide-y divide-border">
                {top.map((item) => (
                  <li key={item.id_contrato}>
                    <Link to={`/contratos/${item.id_contrato}`} className="grid items-center gap-2 py-3 hover:bg-muted/60 sm:grid-cols-[7rem_9rem_1fr_auto]">
                      <strong className="text-sm">{item.id_contrato}</strong>
                      <ProbabilityBar value={item.probability} />
                      <span className="text-sm">{item.recommended_action}<span className="block truncate text-xs text-muted-foreground">{item.alert_reason}</span></span>
                      <RiskBadge level={item.risk_level} />
                    </Link>
                  </li>
                ))}
              </ul>
            </Card>
            <Card className="p-5">
              <CardTitle title="Señal que más eleva el riesgo" hint="Principal factor de cada contrato en alerta (asociación, no causa)" />
              <Ranking rows={data.drivers} empty="Disponible cuando exista un modelo entrenado." />
            </Card>
          </div>

          {report?.early_delay && report.trend.length > 0 && (
            <div className="grid gap-4 xl:grid-cols-[1.4fr_1fr]">
              <Card className="p-5">
                <CardTitle title="Cómo cambia la cartera" hint="Contratos por situación en cada corte semanal (hechos observados)" />
                <div className="h-56">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={report.trend.map((row) => ({ ...row, label: shortDate(row.cutoff) }))}>
                      <CartesianGrid vertical={false} stroke={chart.grid} />
                      <XAxis dataKey="label" tickLine={false} fontSize={11} />
                      <YAxis width={36} tickLine={false} axisLine={false} fontSize={11} />
                      <Tooltip cursor={{ fill: "#eff3f9" }} />
                      <Legend iconType="square" wrapperStyle={{ fontSize: 12 }} formatter={(value) => <span className="text-foreground">{value}</span>} />
                      <Bar isAnimationActive={false} name="Al día" dataKey="current" stackId="a" fill={chart.primary} />
                      <Bar isAnimationActive={false} name="1–6 días" dataKey="early_overdue" stackId="a" fill={chart.secondary} />
                      <Bar isAnimationActive={false} name="7+ días" dataKey="in_default" stackId="a" fill={chart.critical} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </Card>
              <Card className="border-amber-300 p-5">
                <CardTitle title="Hallazgo para operar distinto" hint="Asociación observada; no demuestra causalidad" />
                <p className="text-5xl font-bold tracking-tight text-orange-700">{number(report.early_delay.relative_risk ?? 0, 1)}×</p>
                <p className="mt-2 text-sm">Un contrato con atraso de 1 a 6 días llegó a 7+ días en <strong>{percent(report.early_delay.rate_late)}</strong> de los casos; uno al día, en <strong>{percent(report.early_delay.rate_current)}</strong>.</p>
                <p className="mt-2 text-sm">Son {percent(report.early_delay.share_of_rows, 0)} de los contratos evaluados y concentran {percent(report.early_delay.share_of_new_defaults, 0)} de los nuevos atrasos: gestionar desde el primer día de atraso, sin esperar al séptimo.</p>
                {report.early_delay.interval && <p className="mt-2 text-xs text-muted-foreground">Intervalo 95% del riesgo relativo (remuestreo por contrato): {number(report.early_delay.interval.low, 1)}× a {number(report.early_delay.interval.high, 1)}×.</p>}
              </Card>
            </div>
          )}

          <div className="grid gap-4 xl:grid-cols-3">
            <Card className="p-5">
              <CardTitle title="Distribución de riesgo" hint="Contratos aún sin mora, por probabilidad" />
              {data.histogram.length ? (
                <div className="h-56" role="img" aria-label={data.histogram.map((row) => `${row.label}: ${row.count}`).join(", ")}>
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={data.histogram} margin={{ top: 16 }}>
                      <CartesianGrid vertical={false} stroke={chart.grid} />
                      <XAxis dataKey="label" tickLine={false} fontSize={11} interval={0} />
                      <YAxis hide />
                      <Tooltip cursor={{ fill: "#eff3f9" }} formatter={(value) => [value, "Contratos"]} />
                      <Bar isAnimationActive={false} dataKey="count" fill={chart.primary} radius={[4, 4, 0, 0]} maxBarSize={36}>
                        <LabelList dataKey="count" position="top" fontSize={11} fill={chart.text} />
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : <p className="text-sm text-muted-foreground">Disponible cuando exista un modelo entrenado.</p>}
            </Card>
            <Card className="p-5">
              <CardTitle title="Gestiones propuestas" hint="Alertas preventivas y mora vigente" />
              <Ranking rows={data.actions} empty="Sin gestiones pendientes." />
            </Card>
            <Card className="flex flex-col p-5">
              <CardTitle title="¿Qué tan bien anticipa?" hint="Recall@20% eligiendo el modelo solo con cortes anteriores" />
              {report && chosen ? (
                <>
                  <p className="text-5xl font-bold tracking-tight text-primary">{percent((report.nested?.model ?? chosen.test).recall_at_20, 0)}</p>
                  <p className="mt-2 text-sm">de los nuevos atrasos quedaron dentro del 20% marcado, frente a <strong>{percent((report.nested?.rule ?? report.heuristic.test).recall_at_20, 0)}</strong> de una regla por atraso actual y 20% al azar.</p>
                  <p className="mt-1 text-xs text-muted-foreground">{(report.nested?.model ?? chosen.test).positives} atrasos reales evaluados. Modelo operativo en los 2 últimos cortes: {percent(chosen.test.recall_at_20, 0)} frente a {percent(report.heuristic.test.recall_at_20, 0)} de la regla. Mismo modelo sin GPS: {percent(report.gps_comparison.pagos.all.recall_at_20, 0)}; con GPS: {percent(report.gps_comparison.pagos_gps.all.recall_at_20, 0)}.</p>
                  <Link to="/rendimiento" className="mt-auto pt-3 text-sm font-semibold text-primary hover:underline">Ver validación completa</Link>
                </>
              ) : <p className="text-sm text-muted-foreground">Sin validación disponible todavía.</p>}
            </Card>
          </div>
        </>
      )}
    </div>
  )
}
