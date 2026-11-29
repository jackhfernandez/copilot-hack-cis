import { useQuery } from "@tanstack/react-query"
import { Lightbulb } from "lucide-react"
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"
import { CardTitle, PageHeading, ProvenanceNotice, QueryState, Stat } from "@/components/PageElements"
import { Card } from "@/components/ui/card"
import { chart, cn, number, percent, shortDate } from "@/lib/utils"
import { api } from "@/services/api"
import type { ModelReport } from "@/types/api"

const SETS = { pagos: "Solo pagos", pagos_gps: "Pagos + GPS" }

function points(value: number) {
  return `${value >= 0 ? "+" : ""}${number(value * 100, 1)} pp`
}

function Report({ report }: { report: ModelReport }) {
  const { gps_comparison: gps, data } = report
  const before = gps.pagos.test.recall_at_20 ?? 0
  const after = gps.pagos_gps.test.recall_at_20 ?? 0
  const interval = gps.interval
  const inconclusive = !interval || (interval.low <= 0 && interval.high >= 0)
  const wins = gps.by_model.filter((row) => row.delta > 0).length
  return (
    <>
      <ProvenanceNotice />
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Solo pagos · prueba" value={percent(before)} hint={`Recall@20% · ${gps.family}`} />
        <Stat label="Pagos + GPS · prueba" value={percent(after)} tone="primary" hint={`Mismo modelo y mismas filas (${gps.model})`} />
        <Stat label="Cambio al añadir GPS" value={points(after - before)}
          hint={interval ? `IC 95% (todos los cortes evaluados): ${points(interval.low)} a ${points(interval.high)}` : "Sin intervalo"} />
        <Stat label="Regla sin ML · prueba" value={percent(report.heuristic.test.recall_at_20)} hint="Ordenar por atraso actual. Al azar: 20%" />
      </div>
      <Card className={cn("p-4 text-sm", inconclusive ? "border-amber-300 bg-amber-50" : "border-emerald-300 bg-emerald-50")}>
        <strong>Lectura honesta:</strong>{" "}
        {inconclusive
          ? "el intervalo de la mejora incluye el cero: con estos datos el aporte del GPS aún no es concluyente."
          : interval.low > 0 ? "el intervalo de la mejora queda por encima de cero: el GPS aporta señal en estos cortes." : "en estos cortes añadir GPS empeora la anticipación."}
        {" "}El GPS mejora el Recall@20% en {wins} de {gps.by_model.length} configuraciones. La prueba contiene {gps.pagos.test.positives} atrasos reales; con pocas semanas, la varianza es alta.
      </Card>

      <div className="grid gap-4 xl:grid-cols-[1.4fr_1fr]">
        <Card className="p-5">
          <CardTitle title="Recall@20% por corte" hint="Cada corte se predice entrenando solo con etiquetas ya cerradas (validación temporal expansiva y purgada)" />
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={report.weekly.map((row) => ({ ...row, label: `${shortDate(row.cutoff)}${row.period === "prueba" ? " ★" : ""}` }))} barGap={2}>
                <CartesianGrid vertical={false} stroke={chart.grid} />
                <XAxis dataKey="label" tickLine={false} fontSize={11} />
                <YAxis width={42} domain={[0, 1]} tickFormatter={(value) => percent(Number(value), 0)} tickLine={false} axisLine={false} fontSize={11} />
                <Tooltip cursor={{ fill: "#eff3f9" }} formatter={(value) => percent(Number(value))} />
                <Legend iconType="square" wrapperStyle={{ fontSize: 12 }} formatter={(value) => <span className="text-foreground">{value}</span>} />
                <Bar isAnimationActive={false} name="Solo pagos" dataKey="baseline_recall" fill={chart.secondary} radius={[4, 4, 0, 0]} maxBarSize={26} />
                <Bar isAnimationActive={false} name="Pagos + GPS" dataKey="advanced_recall" fill={chart.primary} radius={[4, 4, 0, 0]} maxBarSize={26} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <p className="text-xs text-muted-foreground">★ Cortes de prueba. Atrasos reales por corte: {report.weekly.map((row) => `${shortDate(row.cutoff)}: ${row.positives}`).join(" · ")}.</p>
        </Card>
        <Card className="p-5">
          <CardTitle title="Hallazgos" hint="Calculados sobre cortes etiquetados" />
          <ul className="space-y-4">
            {report.findings.map((finding) => (
              <li key={finding.title} className="flex gap-3 text-sm">
                <Lightbulb className="mt-0.5 size-4 shrink-0 text-amber-600" aria-hidden />
                <p><strong className="block">{finding.title}</strong>{finding.detail}</p>
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <Card className="p-5">
        <CardTitle title="Comparación de modelos" hint="La selección usa solo desarrollo; la columna de prueba se mira una vez. La fila resaltada es el modelo operativo." />
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-sm">
            <thead className="section-label border-b border-border">
              <tr>{["Modelo", "Variables", "Recall@20% desarrollo", "Recall@20% prueba", "Precisión@20% prueba", "PR-AUC prueba", "Brier prueba"].map((title) => <th key={title} className="px-3 py-2">{title}</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-border tabular-nums">
              {report.table.map((row) => {
                const chosen = row.model === report.selected.model && row.feature_set === report.selected.feature_set
                return (
                  <tr key={`${row.model}-${row.feature_set}`} className={cn(chosen && "bg-blue-50 font-semibold")}>
                    <td className="px-3 py-2">{row.family} <span className="text-xs text-muted-foreground">{row.model}</span>{chosen && " ✓"}</td>
                    <td className="px-3 py-2">{SETS[row.feature_set]}</td>
                    <td className="px-3 py-2">{percent(row.development.recall_at_20)}</td>
                    <td className="px-3 py-2">{percent(row.test.recall_at_20)}</td>
                    <td className="px-3 py-2">{percent(row.test.precision_at_20)}</td>
                    <td className="px-3 py-2">{row.test.average_precision === null ? "n/d" : number(row.test.average_precision, 3)}</td>
                    <td className="px-3 py-2">{number(row.test.brier, 4)}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </Card>

      <Card className="p-5">
        <CardTitle title="Datos y calidad de variables"
          hint={`${data.contracts} contratos · ${data.labeled_rows} filas etiquetadas (${data.positives} positivos) · ${data.contracts_with_gps} vehículos con GPS · ${number(data.gps_vehicle_days)} días-vehículo con señal`} />
        <p className="mb-3 text-xs text-muted-foreground">
          Etiquetas: {report.label_source}. Evaluación: {report.evaluation_source}. Prueba: {report.test_cutoffs.map(shortDate).join(", ")}. Generado: {new Date(report.generated_at).toLocaleString("es-PE")}.
        </p>
        <details>
          <summary className="cursor-pointer text-sm font-semibold text-primary">Ver las {report.quality.length} variables</summary>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-xs">
              <thead className="section-label border-b border-border">
                <tr>{["Variable", "Grupo", "Faltante", "Media si se atrasó", "Media si no", "Diferencia estand.", "Alertas"].map((title) => <th key={title} className="px-2 py-2">{title}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-border tabular-nums">
                {report.quality.map((row) => (
                  <tr key={row.feature}>
                    <td className="px-2 py-1.5 font-mono">{row.feature}</td>
                    <td className="px-2 py-1.5">{row.group}</td>
                    <td className="px-2 py-1.5">{percent(row.missing)}</td>
                    <td className="px-2 py-1.5">{row.mean_positive ?? "n/d"}</td>
                    <td className="px-2 py-1.5">{row.mean_negative ?? "n/d"}</td>
                    <td className="px-2 py-1.5">{row.standardized_difference ?? "n/d"}</td>
                    <td className="px-2 py-1.5">{row.issues.join(", ") || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      </Card>
    </>
  )
}

export default function MetricsPage() {
  const query = useQuery({ queryKey: ["metrics"], queryFn: ({ signal }) => api.metrics(signal) })
  return (
    <div className="space-y-5">
      <PageHeading eyebrow="Evidencia del modelo" title="Rendimiento y aporte del GPS"
        description="Del 20% marcado como de mayor riesgo, ¿cuántos nuevos atrasos reales quedaron dentro? Se compara el mismo estimador con y sin telemetría." />
      <QueryState pending={query.isPending} error={query.error} retry={() => query.refetch()} />
      {query.data && (query.data.report ? <Report report={query.data.report} /> : (
        <Card className="p-6 text-sm">Aún no hay un modelo validado. Descarga la telemetría y ejecuta el entrenamiento local; no se muestran métricas inventadas.</Card>
      ))}
    </div>
  )
}
