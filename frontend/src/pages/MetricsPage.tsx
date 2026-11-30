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
  const ruleGap = report.uncertainty.operative_vs_rule_test
  const nestedGap = report.uncertainty.nested_vs_rule
  const only = report.diagnostics?.gps_only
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

      {report.operative && (
        <Card className="p-5">
          <CardTitle title="Comparación de estrategias" hint="Recall@20% por periodo. La prueba ya fue examinada en iteraciones anteriores: no es una evaluación final independiente." />
          <div className="overflow-x-auto">
            <table className="w-full min-w-[560px] text-left text-sm tabular-nums">
              <thead className="section-label border-b border-border">
                <tr>{["Estrategia", "Desarrollo", "Prueba (examinada)", "Brier prueba"].map((title) => <th key={title} className="px-3 py-2">{title}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-border">
                {[
                  { name: "Regla por atraso actual", scores: report.heuristic },
                  { name: "Mismo modelo · solo pagos", scores: gps.pagos },
                  { name: "Mismo modelo · pagos + GPS", scores: gps.pagos_gps },
                  ...(only ? [{ name: "Solo GPS (diagnóstico)", scores: only }] : []),
                  { name: `Modelo operativo (${report.selected.model})`, scores: report.operative },
                ].map((row) => (
                  <tr key={row.name}>
                    <td className="px-3 py-2">{row.name}</td>
                    <td className="px-3 py-2">{percent(row.scores.development.recall_at_20)}</td>
                    <td className="px-3 py-2">{percent(row.scores.test.recall_at_20)}</td>
                    <td className="px-3 py-2">{number(row.scores.test.brier, 4)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ul className="mt-3 space-y-1 text-sm">
            {report.nested && <li><strong>Selección anidada</strong> (modelo sin optimizar, elegido solo con cortes anteriores, {report.nested.cutoffs} cortes): {percent(report.nested.model.recall_at_20)} frente a {percent(report.nested.rule.recall_at_20)} de la regla.{nestedGap && ` Intervalo 95% de la diferencia: ${points(nestedGap.low)} a ${points(nestedGap.high)}.`}</li>}
            {ruleGap && <li><strong>Modelo operativo frente a la regla en prueba</strong>, intervalo 95% por contrato: {points(ruleGap.low)} a {points(ruleGap.high)}. {ruleGap.low > 0 ? "Queda por encima de cero." : "Incluye el cero: no es concluyente."}</li>}
            {report.uncertainty.gps_same_model_weeks && <li><strong>Aporte del GPS remuestreando además semanas</strong> (orientativo, pocas semanas): {points(report.uncertainty.gps_same_model_weeks.low)} a {points(report.uncertainty.gps_same_model_weeks.high)}.</li>}
            {report.calibration && <li><strong>Calibración:</strong> {report.calibration.applied ? "aplicada porque mejoró el Brier posterior." : "no se aplicó: no mejoró el Brier posterior."}</li>}
          </ul>
        </Card>
      )}

      {report.denominators.length > 0 && (
        <Card className="p-5">
          <CardTitle title="¿20% de qué? Depende de la regla oficial" hint="Mismo modelo y mismos atrasos. Cambia el cupo: sobre contratos prevenibles o sobre toda la cartera (configurable en politica.json)" />
          <div className="overflow-x-auto">
            <table className="w-full min-w-[520px] text-left text-sm tabular-nums">
              <thead className="section-label border-b border-border">
                <tr>{["Estrategia", "20% de prevenibles", "20% de toda la cartera", "Prevenibles marcados con este cupo"].map((title) => <th key={title} className="px-2 py-2">{title}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-border">
                {report.denominators.map((row) => (
                  <tr key={row.strategy}><td className="px-2 py-1.5">{row.strategy}</td><td className="px-2 py-1.5">{percent(row.eligible_only)}</td><td className="px-2 py-1.5">{percent(row.all_contracts)}</td><td className="px-2 py-1.5">{percent(row.eligible_share_marked)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-muted-foreground">La segunda cifra es mayor porque se atiende a más contratos, no porque el modelo sea mejor.</p>
        </Card>
      )}

      {report.ablation.length > 0 && (
        <div className="grid gap-4 xl:grid-cols-[1.2fr_1fr]">
          <Card className="p-5">
            <CardTitle title="Ablación: ¿qué grupo de variables aporta?" hint={`${gps.family} con pagos + GPS, quitando un grupo cada vez`} />
            <div className="overflow-x-auto">
              <table className="w-full min-w-[480px] text-left text-sm tabular-nums">
                <thead className="section-label border-b border-border">
                  <tr>{["Configuración", "Variables", "Recall@20% desarrollo", "Recall@20% prueba"].map((title) => <th key={title} className="px-2 py-2">{title}</th>)}</tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {report.ablation.map((row) => (
                    <tr key={row.group}>
                      <td className="px-2 py-1.5">{row.group}</td><td className="px-2 py-1.5">{row.features}</td>
                      <td className="px-2 py-1.5">{percent(row.development.recall_at_20)}</td><td className="px-2 py-1.5">{percent(row.test.recall_at_20)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
          <Card className="p-5">
            <CardTitle title="Variables con más peso" hint="Aporte medio absoluto en el modelo operativo, corte actual" />
            <ul className="space-y-2">
              {report.importance.slice(0, 10).map((row) => (
                <li key={row.feature}>
                  <div className="flex justify-between gap-3 text-sm"><span>{row.label}</span><span className="text-xs text-muted-foreground">{row.group}</span></div>
                  <div className="mt-1 h-2 rounded-r bg-muted" aria-hidden>
                    <div className="h-full rounded-r" style={{ width: `${(row.weight / report.importance[0].weight) * 100}%`, background: chart.primary }} />
                  </div>
                </li>
              ))}
            </ul>
          </Card>
        </div>
      )}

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
                <Bar isAnimationActive={false} name="Regla" dataKey="rule_recall" fill={chart.text} radius={[4, 4, 0, 0]} maxBarSize={26} />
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
        <CardTitle title="Comparación de modelos" hint="La selección usa solo desarrollo; las columnas de prueba son cortes ya examinados. La fila resaltada es el modelo operativo." />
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
