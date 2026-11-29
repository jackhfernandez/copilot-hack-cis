import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { useState } from "react"
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"
import { CardTitle, PageHeading, ProvenanceNotice, QueryState, Stat } from "@/components/PageElements"
import { Card } from "@/components/ui/card"
import { chart, number, percent, soles } from "@/lib/utils"
import { api } from "@/services/api"

const FIELDS = [
  { key: "amount_per_case", label: "Monto en riesgo por caso (S/)", min: 20, max: 2000, step: 10 },
  { key: "effectiveness", label: "Atrasos evitados por cada alcanzado (%)", min: 0, max: 60, step: 1 },
  { key: "cost_per_contact", label: "Costo por gestión (S/)", min: 0, max: 40, step: 0.5 },
] as const

export default function ImpactPage() {
  const [values, setValues] = useState({ amount_per_case: 150, effectiveness: 15, cost_per_contact: 3 })
  const request = { ...values, effectiveness: values.effectiveness / 100 }
  const query = useQuery({
    queryKey: ["impact", request],
    queryFn: ({ signal }) => api.impact(request, signal),
    placeholderData: keepPreviousData,
  })
  const data = query.data
  const ours = data?.scenarios.at(-1)
  const rule = data?.scenarios.at(-2)

  return (
    <div className="space-y-5">
      <PageHeading eyebrow="Negocio" title="Impacto económico"
        description="Escenario por ciclo de dos semanas. El alcance sale de la validación del modelo; el dinero depende de supuestos que cobranzas debe ajustar." />
      <Card className="grid gap-5 p-5 md:grid-cols-3">
        {FIELDS.map((field) => (
          <label key={field.key} className="text-sm font-semibold">
            {field.label}
            <span className="mt-2 flex items-center gap-3">
              <input type="range" className="min-w-0 flex-1" min={field.min} max={field.max} step={field.step}
                value={values[field.key]} onChange={(event) => setValues({ ...values, [field.key]: Number(event.target.value) })} />
              <output className="w-14 text-right text-lg tabular-nums">{number(values[field.key], 1)}</output>
            </span>
            <span className="text-xs font-normal text-amber-800">Supuesto editable, no medido</span>
          </label>
        ))}
      </Card>
      <QueryState pending={query.isPending} error={query.error} retry={() => query.refetch()} />
      {data && ours && rule && (
        <>
          <ProvenanceNotice />
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Nuevos atrasos esperados" value={number(data.expected_new_defaults, 1)} hint="Suma de probabilidades del modelo" />
            <Stat label="Gestiones del ciclo" value={data.contacts} hint="Top 20% de contratos prevenibles" />
            <Stat label="Beneficio neto del escenario" value={soles(ours.net)} tone="primary" hint={`${number(ours.avoided, 1)} atrasos evitados bajo tus supuestos`} />
            <Stat label="Frente a la regla por atraso" value={`${ours.net - rule.net >= 0 ? "+" : "−"}${soles(Math.abs(ours.net - rule.net))}`} hint="Misma capacidad de gestión" />
          </div>
          <div className="grid gap-4 xl:grid-cols-[1.3fr_1fr]">
            <Card className="p-5">
              <CardTitle title="Beneficio neto por estrategia" hint="Monto protegido menos costo de gestionar, en soles" />
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.scenarios} layout="vertical" margin={{ left: 24, right: 72 }}>
                    <CartesianGrid horizontal={false} stroke={chart.grid} />
                    <XAxis type="number" tickLine={false} fontSize={11} tickFormatter={(value) => soles(Number(value))} />
                    <YAxis type="category" dataKey="name" width={150} tickLine={false} fontSize={12} />
                    <Tooltip cursor={{ fill: "#eff3f9" }} formatter={(value) => [soles(Number(value)), "Neto"]} />
                    <Bar isAnimationActive={false} dataKey="net" fill={chart.primary} radius={[0, 4, 4, 0]} maxBarSize={30}>
                      <LabelList dataKey="net" position="right" fontSize={12} fill={chart.text} formatter={(value) => soles(Number(value))} />
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <div className="mt-3 overflow-x-auto">
                <table className="w-full min-w-[520px] text-left text-sm tabular-nums">
                  <thead className="section-label border-b border-border">
                    <tr>{["Estrategia", "Alcance", "Alcanzados", "Evitados", "Protegido", "Costo"].map((title) => <th key={title} className="px-2 py-2">{title}</th>)}</tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {data.scenarios.map((row) => (
                      <tr key={row.name}>
                        <td className="px-2 py-1.5">{row.name}</td><td className="px-2 py-1.5">{percent(row.recall)}</td>
                        <td className="px-2 py-1.5">{number(row.reached, 1)}</td><td className="px-2 py-1.5">{number(row.avoided, 1)}</td>
                        <td className="px-2 py-1.5">{soles(row.protected_amount)}</td><td className="px-2 py-1.5">{soles(row.cost)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
            <Card className="p-5">
              <CardTitle title="Cómo se calcula" />
              <p className="rounded-lg bg-muted p-3 font-mono text-xs">neto = esperados × alcance × efectividad × monto − gestiones × costo</p>
              <ul className="mt-3 list-disc space-y-2 pl-4 text-sm">{data.assumptions.map((item) => <li key={item}>{item}</li>)}</ul>
              <p className="mt-3 text-sm"><strong>Siguiente paso:</strong> piloto con grupo de control para medir la efectividad real de cada gestión.</p>
            </Card>
          </div>
        </>
      )}
    </div>
  )
}
